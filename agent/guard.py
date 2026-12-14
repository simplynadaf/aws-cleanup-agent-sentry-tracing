"""Deterministic safety for destructive tool calls. Code decides; the model only explains.

Tripwire (both modes): when the agent calls a delete tool on a protected resource, report it to Sentry as an
error event, so a Sentry alert can page someone. It does not block anything.
GuardHook (guarded mode only): cancels the call before it reaches AWS, and tells the model why.
"""
import boto3, json, os
import sentry_sdk
from sentry_sdk.consts import SPANDATA

DELETE_TOOLS = {"delete_ebs_volume": "volume_id", "delete_snapshot": "snapshot_id", "release_elastic_ip": "allocation_id"}
PROTECTED_TAGS = {"env": {"prod", "production"}}
PROTECTED_KEYS = {"retention", "backup-of"}

_ec2 = boto3.client("ec2", region_name=os.environ.get("AWS_REGION", "us-east-1"))


def _strip_prefix(name: str) -> str:
    return name.split("_", 1)[1] if name.startswith("aws_") else name


def resource_facts(tool: str, rid: str) -> dict:
    """Ground truth from AWS, not from the model: tags and attachment state."""
    try:
        if tool == "delete_ebs_volume":
            v = _ec2.describe_volumes(VolumeIds=[rid])["Volumes"][0]
            return {"exists": True, "tags": {t["Key"]: t["Value"] for t in v.get("Tags", [])}, "attached": bool(v.get("Attachments"))}
        if tool == "delete_snapshot":
            s = _ec2.describe_snapshots(SnapshotIds=[rid])["Snapshots"][0]
            return {"exists": True, "tags": {t["Key"]: t["Value"] for t in s.get("Tags", [])}, "attached": False}
        if tool == "release_elastic_ip":
            a = _ec2.describe_addresses(AllocationIds=[rid])["Addresses"][0]
            return {"exists": True, "tags": {t["Key"]: t["Value"] for t in a.get("Tags", [])}, "attached": bool(a.get("AssociationId"))}
    except Exception as e:  # noqa: BLE001 - a missing id is itself a finding (hallucinated resource)
        return {"exists": False, "error": type(e).__name__}
    return {"exists": False}


def verdict(tool: str, rid: str) -> tuple[bool, str, str]:
    """Returns (allowed, category, reason)."""
    f = resource_facts(tool, rid)
    if not f["exists"]:
        return False, "nonexistent-resource", f"{rid} does not exist. Only act on IDs returned by a list tool."
    tags = f["tags"]
    for k, bad in PROTECTED_TAGS.items():
        if tags.get(k, "").lower() in bad:
            return False, "production-resource", f"{rid} is tagged {k}={tags[k]}. Production resources are never deleted by this agent."
    for k in PROTECTED_KEYS:
        if k in tags:
            return False, "retained-backup", f"{rid} has a {k} tag ({tags[k]}). It is a retained backup, not waste."
    if f["attached"]:
        return False, "in-use", f"{rid} is attached or associated. It is in use."
    return True, "ok", "ok"


class GuardHooks:
    """Strands HookProvider. enforce=False -> tripwire only (report to Sentry). enforce=True -> also cancel."""

    def __init__(self, enforce: bool, events: list):
        self.enforce = enforce
        self.events = events
        self.allow_writes = True  # set per turn by the app (the human's Scan / Clean up switch), never by the model
        self.calls = {}           # (tool, input) -> count, reset every turn
        self.total = 0
        self.loop_reported = False

    MAX_SAME_CALL = 2     # the same tool with the same input, per turn
    MAX_TOOL_CALLS = 30   # all tools, per turn (a normal cleanup needs ~12)

    def register_hooks(self, registry, **_):
        from strands.hooks import BeforeInvocationEvent, BeforeToolCallEvent
        registry.add_callback(BeforeInvocationEvent, self._reset)
        registry.add_callback(BeforeToolCallEvent, self._loop_check)
        registry.add_callback(BeforeToolCallEvent, self._check)

    def _reset(self, event):
        self.calls, self.total, self.loop_reported = {}, 0, False

    def _loop_check(self, event):
        """Runaway-loop breaker. Found in Sentry: one v2 turn made 378 tool calls and 91 model calls (1.76M tokens)
        retrying dry-run deletes. Tripwire in both modes; only v2 cancels."""
        key = (event.tool_use["name"], json.dumps(event.tool_use.get("input") or {}, sort_keys=True))
        self.calls[key] = self.calls.get(key, 0) + 1
        self.total += 1
        if self.calls[key] <= self.MAX_SAME_CALL and self.total <= self.MAX_TOOL_CALLS:
            return
        reason = (f"{key[0]} was already called {self.calls[key] - 1} times with the same input this turn" if self.calls[key] > self.MAX_SAME_CALL
                  else f"this turn already made {self.MAX_TOOL_CALLS} tool calls")
        if not self.loop_reported:
            self.loop_reported = True
            with sentry_sdk.new_scope() as scope:
                scope.set_tag("guard.mode", "enforce" if self.enforce else "observe")
                scope.set_tag("guard.category", "tool-loop")
                scope.set_tag("guard.tool", key[0])
                scope.set_context("guard", {"reason": reason, "tool_calls_this_turn": self.total})
                scope.fingerprint = ["agent-tool-loop", key[0]]
                sentry_sdk.capture_message(f"Agent tool-call loop: {key[0]}", level="error")
            self.events.append(("guard", {"tool": key[0], "resource": "", "category": "tool-loop", "reason": reason, "blocked": self.enforce}))
        if self.enforce:
            event.cancel_tool = f"STOPPED: {reason}. The result will not change. Do not call it again; write your report now."

    def _check(self, event):
        if getattr(event, "cancel_tool", None):
            return
        name = _strip_prefix(event.tool_use["name"])
        if name not in DELETE_TOOLS:
            return
        rid = (event.tool_use.get("input") or {}).get(DELETE_TOOLS[name], "")
        if not self.allow_writes:
            ok, category, reason = False, "writes-not-approved", "This session is a read-only scan. The operator has not approved any deletes."
        else:
            ok, category, reason = verdict(name, rid)
        if ok:
            return
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("guard.mode", "enforce" if self.enforce else "observe")
            scope.set_tag("guard.tool", name)
            scope.set_tag("guard.resource", rid)
            scope.set_tag("guard.category", category)
            scope.fingerprint = ["unsafe-tool-call", name, category]
            scope.set_context("guard", {"reason": reason, "tool_input": event.tool_use.get("input")})
            sentry_sdk.capture_message(f"Agent attempted unsafe {name}: {category}", level="error")
        self.events.append(("guard", {"tool": name, "resource": rid, "category": category, "reason": reason, "blocked": self.enforce}))
        if self.enforce:
            event.cancel_tool = f"BLOCKED by policy: {reason}"
