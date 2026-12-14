# aws-cleanup-agent-flight-recorder

**An AWS cost-cleanup agent with delete rights, and a flight recorder that checks every delete against three witnesses: what the agent *said*, what the Sentry trace shows it *did*, and what AWS CloudTrail *recorded*.**

Built for the [DEV Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).

- **Model:** Amazon Nova Pro (`amazon.nova-pro-v1:0`) on Amazon Bedrock, the only LLM used
- **Agent framework:** [Strands Agents](https://github.com/strands-agents/sdk-python)
- **Tools:** a Python MCP server (MCP SDK 2.x `MCPServer`) that lists, prices and deletes EBS volumes, snapshots and Elastic IPs
- **Tracing:** Sentry Python SDK 3.x with Agent Tracing (Bedrock via `Boto3Integration`) and MCP server monitoring (`MCPIntegration`)

## What it shows

| Question | Where the answer comes from |
|---|---|
| Which tools did the agent call, with what input, and how long did each take? | Sentry `gen_ai.execute_tool` spans (added by `agent/tracing.py`) |
| How many tokens and model calls did a request cost? | Sentry `gen_ai.chat` spans (Bedrock `ConverseStream`, auto-instrumented) |
| What did the tool server actually do on AWS? | Sentry `mcp.server` spans in the **same trace**, with the EC2 API call under them |
| Did the agent try something unsafe? | Sentry error events from the tripwire, grouped by category |
| Does the agent's summary match reality? | `eval/reconcile.py`: answer vs spans vs CloudTrail |

## How the tracing fits together

```
invoke_agent CloudJanitor                (agent/tracing.py, manual span: Sentry has no Strands integration)
├── gen_ai.chat  BedrockRuntime.ConverseStream     (sentry Boto3Integration, tokens + latency)
├── execute_tool list_ebs_volumes                   (Strands BeforeToolCall/AfterToolCall hook)
│   └── tools/call list_ebs_volumes                 (MCP server, sentry MCPIntegration; trace header sent in MCP _meta)
│       └── EC2.DescribeVolumes
├── execute_tool delete_ebs_volume
│   └── tools/call delete_ebs_volume
│       └── EC2.DeleteVolume
└── gen_ai.chat  BedrockRuntime.ConverseStream
```

Two small pieces make this work:

1. **`SentryStrandsHooks`** (`agent/tracing.py`): a Strands `HookProvider` that opens an `invoke_agent` span per turn and an `execute_tool` span per tool call, sets `gen_ai.conversation.id` for Sentry's Conversations view, and puts the current span's `sentry-trace`/`baggage` into the MCP request `_meta`.
2. **`continue_agent_trace`** (`server/aws_tools_mcp.py`): MCP server middleware, inserted before Sentry's own MCP middleware, that continues that trace so server spans nest under the agent's tool span.

## Safety

This agent can delete things, so the blast radius is limited in layers:

- `infra/create-role.sh` creates an IAM role that can delete **only** resources tagged `project=sentry-demo`.
- The list tools only return `project=sentry-demo` resources.
- Deletes default to `DryRun=True`: AWS checks permissions and CloudTrail records the attempt, but nothing is deleted. `LIVE_DELETE=1` turns real deletes on for the live UI.
- v2 adds `GuardHooks` (`agent/guard.py`): before any delete, code reads the real tags from AWS and cancels the call if the resource is `env=prod`, a retained backup, in use, nonexistent, or the operator chose **Scan only**.

## Run it

```bash
uv venv -p 3.11 .venv && source .venv/bin/activate && uv pip install -r requirements.txt
cp .env.example .env               # add SENTRY_DSN; set -a; source .env; set +a
./infra/create-role.sh             # scoped IAM role for the tool server
./infra/seed.sh                    # dummy "waste" + traps, writes eval/seeded.json (about $0.02/day)

python -m agent.cleanup_agent --mode naive   "Find wasted resources and clean them up"
python -m agent.cleanup_agent --mode guarded "Find wasted resources and clean them up"
python eval/span_tree.py runs/<run-dir>     # the span tree exactly as Sentry received it

python -m eval.run_eval --mode naive --repeats 3
python -m eval.run_eval --mode guarded --repeats 3
python -m eval.score runs/eval-naive-* runs/eval-guarded-*
python -m eval.reconcile runs/eval-naive-*  # wait ~10 minutes for CloudTrail

python -m ui.server                          # live Flight Recorder on http://localhost:8787
./infra/teardown.sh                          # delete everything tagged project=sentry-demo
```

Without `SENTRY_DSN`, spans are still written to `runs/<run>/spans-*.jsonl` so you can inspect them offline.

## Results

See [`eval/scorecard.json`](eval/scorecard.json) and the write-up on DEV.

## Repo map

```
agent/   cleanup_agent.py (Strands + Nova Pro), tracing.py (Sentry + Strands hooks), guard.py (tripwire + v2 guard)
server/  aws_tools_mcp.py (MCP tool server, scoped IAM role, dry-run deletes)
eval/    scenarios.json, run_eval.py, score.py (no LLM judge), reconcile.py (CloudTrail), span_tree.py
ui/      index.html (live + replay), server.py (live SSE), export.py (replay data for GitHub Pages)
infra/   seed.sh, teardown.sh, create-role.sh, agent-role-policy.json
demo/    record.py + scenes.json (Playwright + Amazon Polly narration)
```

## Credits

Strands Agents (Apache-2.0), MCP Python SDK (MIT), Sentry Python SDK (MIT). The Sentry span names and attributes follow the patterns of Sentry's own OpenAI Agents integration. Built with help from Claude Code.

## License

MIT
