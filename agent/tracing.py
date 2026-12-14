"""Sentry setup shared by the agent and the MCP tool server.

Two jobs:
1. init_sentry(): turn on Sentry with Bedrock (boto3) auto-instrumentation and gen_ai inputs/outputs.
   Every span envelope is also written to runs/<run_id>/spans.jsonl so the Flight Recorder UI and the
   reconciler can read the exact data Sentry received. With no SENTRY_DSN, spans go only to that file.
2. SentryStrandsHooks: Sentry has no Strands Agents integration, so this Strands HookProvider emits the
   missing gen_ai spans (invoke_agent around each turn, execute_tool around each tool call), sets the
   conversation id for Sentry's Conversations view, and records agent name and tool results.
"""
import json, os, threading, time
from pathlib import Path

import sentry_sdk
from sentry_sdk.consts import OP, SPANDATA
from sentry_sdk.integrations.boto3 import Boto3Integration
from sentry_sdk.traces import SpanStatus
from sentry_sdk.transport import HttpTransport, Transport

ROOT = Path(__file__).resolve().parent.parent
_lock = threading.Lock()


def _tee(envelope, path: Path):
    with _lock, path.open("a") as f:
        for item in envelope.items:
            if item.payload.json is not None:
                f.write(json.dumps({"type": item.type, "ts": time.time(), "payload": item.payload.json}) + "\n")


_INITIALISED = {}


def init_sentry(run_dir: Path, service: str, extra_integrations=()):
    run_dir.mkdir(parents=True, exist_ok=True)
    spans_file = run_dir / f"spans-{service}.jsonl"
    if _INITIALISED.get(service) == spans_file:  # many agents in one eval process share one client
        return spans_file
    if _INITIALISED.get(service):
        sentry_sdk.flush(timeout=10)
    _INITIALISED[service] = spans_file
    dsn = os.environ.get("SENTRY_DSN")

    if dsn:
        class Tee(HttpTransport):
            def capture_envelope(self, envelope):
                _tee(envelope, spans_file)
                super().capture_envelope(envelope)
    else:
        class Tee(Transport):  # offline: file only
            def capture_envelope(self, envelope):
                _tee(envelope, spans_file)

    sentry_sdk.init(
        dsn=dsn or "https://offline@o0.ingest.sentry.io/0",
        transport=Tee,
        traces_sample_rate=1.0,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "demo"),
        release=os.environ.get("APP_VERSION", "dev"),
        server_name=service,
        data_collection={"gen_ai": {"inputs": True, "outputs": True}},
        integrations=[Boto3Integration(), *extra_integrations],
    )
    return spans_file


class SentryStrandsHooks:
    """Strands HookProvider -> Sentry gen_ai spans (invoke_agent + execute_tool)."""

    def __init__(self, agent_name: str, conversation_id: str, user_id: str = "demo-operator", mcp_client=None):
        self.agent_name = agent_name
        self.mcp_client = mcp_client
        self.conversation_id = conversation_id
        self.user_id = user_id
        self._agent_span = None
        self._tool_spans = {}
        self.events = []  # (kind, payload) for the live UI / reconciler

    # -- Strands HookProvider protocol --
    def register_hooks(self, registry, **_):
        from strands.hooks import (AfterInvocationEvent, AfterToolCallEvent,
                                   BeforeInvocationEvent, BeforeToolCallEvent)
        registry.add_callback(BeforeInvocationEvent, self._before_invocation)
        registry.add_callback(AfterInvocationEvent, self._after_invocation)
        registry.add_callback(BeforeToolCallEvent, self._before_tool)
        registry.add_callback(AfterToolCallEvent, self._after_tool)

    # The invoke_agent span is opened by run_turn() on the caller's thread so the Bedrock spans
    # (created on Strands' worker thread, which copies contextvars) nest under it.
    def start_turn(self, user_text: str, system_prompt: str):
        # One Sentry trace per turn. Without this, every root span in the process reuses the scope's propagation
        # context and Sentry shows the whole session as one giant trace. Turns are linked by conversation id instead.
        sentry_sdk.traces.new_trace()
        sentry_sdk.ai.set_conversation_id(self.conversation_id)
        sentry_sdk.set_user({"id": self.user_id})
        span = sentry_sdk.start_span(
            name=f"invoke_agent {self.agent_name}",
            attributes={
                "sentry.op": OP.GEN_AI_INVOKE_AGENT,
                "sentry.origin": "manual.strands_hooks",
                SPANDATA.GEN_AI_OPERATION_NAME: "invoke_agent",
                SPANDATA.GEN_AI_AGENT_NAME: self.agent_name,
                SPANDATA.GEN_AI_CONVERSATION_ID: self.conversation_id,
                SPANDATA.GEN_AI_REQUEST_MODEL: os.environ.get("MODEL_ID", "amazon.nova-pro-v1:0"),
                SPANDATA.GEN_AI_PROVIDER_NAME: "aws.bedrock",
                SPANDATA.GEN_AI_REQUEST_MESSAGES: json.dumps([
                    {"role": "system", "content": [{"type": "text", "text": system_prompt}]},
                    {"role": "user", "content": [{"type": "text", "text": user_text}]}]),
            },
        )
        self._agent_span = span
        return span

    def end_turn(self, answer: str, usage: dict | None = None, error: Exception | None = None):
        span = self._agent_span
        if span is None:
            return
        span.set_attribute(SPANDATA.GEN_AI_RESPONSE_TEXT, json.dumps([answer]))
        if usage:
            span.set_attribute(SPANDATA.GEN_AI_USAGE_INPUT_TOKENS, usage.get("inputTokens", 0))
            span.set_attribute(SPANDATA.GEN_AI_USAGE_OUTPUT_TOKENS, usage.get("outputTokens", 0))
            span.set_attribute(SPANDATA.GEN_AI_USAGE_TOTAL_TOKENS, usage.get("totalTokens", 0))
        if error:
            span.status = SpanStatus.ERROR
        span.end()
        self._agent_span = None

    def _before_invocation(self, event):
        pass

    def _after_invocation(self, event):
        pass

    def _before_tool(self, event):
        tu = event.tool_use
        span = sentry_sdk.start_span(
            name=f"execute_tool {tu['name']}",
            parent_span=self._agent_span,
            active=False,
            attributes={
                "sentry.op": OP.GEN_AI_EXECUTE_TOOL,
                "sentry.origin": "manual.strands_hooks",
                SPANDATA.GEN_AI_OPERATION_NAME: "execute_tool",
                SPANDATA.GEN_AI_TOOL_NAME: tu["name"],
                SPANDATA.GEN_AI_TOOL_INPUT: json.dumps(tu.get("input", {})),
                SPANDATA.GEN_AI_AGENT_NAME: self.agent_name,
                SPANDATA.GEN_AI_CONVERSATION_ID: self.conversation_id,
            },
        )
        self._tool_spans[tu["toolUseId"]] = span
        if self.mcp_client is not None:  # propagate this span to the MCP server via the request _meta
            self.mcp_client._meta = dict(span._iter_headers())
        self.events.append(("tool_call", {"name": tu["name"], "input": tu.get("input", {}), "id": tu["toolUseId"]}))

    def _after_tool(self, event):
        tu = event.tool_use
        span = self._tool_spans.pop(tu["toolUseId"], None)
        result = event.result or {}
        text = " ".join(c.get("text", "") for c in result.get("content", []) if isinstance(c, dict))
        status = result.get("status", "success")
        cancelled = getattr(event, "cancel_message", None)
        if span is not None:
            span.set_attribute(SPANDATA.GEN_AI_TOOL_OUTPUT, text[:5000])
            span.set_attribute("tool.status", status)
            if status == "error" or event.exception is not None:
                span.status = SpanStatus.ERROR
            span.end()
        self.events.append(("tool_result", {"name": tu["name"], "id": tu["toolUseId"], "status": status, "text": text[:2000]}))
