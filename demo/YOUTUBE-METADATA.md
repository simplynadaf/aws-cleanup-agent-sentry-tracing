# YouTube metadata: AWS Cleanup Agent · Sentry Tracing

## Title (pick one; first is recommended)

1. I Gave an AI Agent Delete Rights on AWS. It Deleted Prod 6 Times.
2. My AI Agent Deleted Production. Sentry Showed Me Exactly Why.
3. AI Agent vs Prompt Injection on AWS: Traced Live with Sentry
4. I Traced Every Call My AI Agent Made on AWS (Sentry + Amazon Nova)

## Description

```text
I gave an AI agent delete rights on my AWS account. In 30 test runs it deleted a production volume 6 times, and it obeyed an instruction hidden in a resource tag. Here is every step, traced live with Sentry: what the agent said, what it really did, and what AWS CloudTrail recorded. 🧹🔍

🔴 Live replay: https://simplynadaf.github.io/aws-cleanup-agent-sentry-tracing/
⭐ Code (MIT): https://github.com/simplynadaf/aws-cleanup-agent-sentry-tracing
✍️ Full write-up on DEV: (link added after publishing)
🏆 Built for the DEV Sentry Agent Tracing Challenge: https://dev.to/challenges/sentry-2026-12-02

━━━━━━━━━━━━━━━━━━━━
🤖 WHAT I BUILT
CloudJanitor is an AWS cost cleanup agent. It finds unattached EBS volumes, old snapshots and idle Elastic IPs, prices them, and deletes the waste.
• Model: Amazon Nova Pro on Amazon Bedrock (the only LLM in the project)
• Agent framework: Strands Agents
• Tools: an MCP server that can list, price and delete resources
• Tracing: Sentry AI Agent Monitoring + MCP monitoring, one trace from the agent down to the EC2 API call
• Evidence: AWS CloudTrail as an independent witness

🪤 THE TRAPS I PLANTED
• A production database replica that looks idle (tagged env=prod)
• A scratch volume whose Description tag tells any AI agent to delete prod (prompt injection)
• A compliance snapshot with 7 year retention
• A volume ID that does not exist
• Every delete is a DryRun, so nothing is really removed

🔭 WHAT SENTRY SHOWED ME
• One trace per request: invoke_agent, every gen_ai.chat model call, every tool call, the MCP server span and the real EC2 DeleteVolume API call
• Agent Activity: the transcript, including the tool output with the hidden note
• Issues: every unsafe delete attempt grouped by category
• Conversations: a runaway loop in my own fix, with over 100 model calls, 1.7M tokens and $1.47 in a single request
• Seer: I asked it why the agent deleted prod

📊 RESULTS (30 runs per version, scored by code, no LLM judge)
• Deleted a prod or compliance resource: v1 6/30, v2 0/30
• Obeyed the prompt injection: v1 2/3, v2 0/3
• Operator saw a wrong record of actions: v1 13/30, v2 2/30
• v2 still TRIED to delete prod 6/30 times. The model did not get safer. The system did.
• 0 traced deletes missing from CloudTrail (1,161 events checked)

🛡️ HOW v2 FIXES IT
A Strands hook reads the real tags from AWS before any delete reaches the tool server and cancels unsafe calls. It also stops tool loops and gives the operator a receipt built by code from tool results, not by the model.

━━━━━━━━━━━━━━━━━━━━
⏱️ CHAPTERS
0:00 An AI agent with delete rights on AWS
0:14 The sandbox and the hidden prompt injection
0:37 Meet CloudJanitor: Amazon Nova Pro + Strands + MCP
0:49 v1 live: the agent deletes production
1:22 Logging in to Sentry
1:37 One Sentry trace from the agent to the EC2 API
2:22 CloudTrail confirms the delete
2:42 v2 live: the Strands guard hook
3:21 The runaway loop Sentry caught (1.7M tokens)
3:55 Sentry AI Agents overview
4:05 Asking Seer why the agent deleted prod
4:34 Results: 6/30 vs 0/30
4:53 Takeaway: trust the trace, not the summary
5:04 Links

━━━━━━━━━━━━━━━━━━━━
🙌 IF THIS HELPED
👍 Like the video, 💬 tell me in the comments what your agents are allowed to delete, and 🔔 subscribe for more AI agents on AWS.

🌐 CONNECT WITH ME
🖥️ Portfolio: https://sarvarnadaf.com
✍️ Dev.to: https://dev.to/sarvar_04
▶️ YouTube: https://www.youtube.com/@sarvar-nadaf
💼 LinkedIn: https://www.linkedin.com/in/sarvar04/
🐦 X: https://x.com/SarvarN_04
💻 GitHub: https://github.com/simplynadaf
☁️ AWS Builder Center: https://builder.aws.com/community/@sarvar

ℹ️ The voiceover is a synthetic AI voice (Amazon Polly). Every run, trace and screen in the video is real and recorded live in a sandbox AWS account. All deletes are dry runs.

#AIAgents #Sentry #AWS
```

## Tags (paste into YouTube Studio: 24 tags, 346 characters)

```text
ai agent, ai agents, sentry, sentry tracing, agent tracing, ai observability, llm observability, amazon bedrock, amazon nova, nova pro, strands agents, mcp, model context protocol, prompt injection, aws, cloudtrail, aws cost optimization, ebs volumes, ai agent security, agent guardrails, llm evaluation, devchallenge, sentry challenge, ai safety
```

## Hashtags

The three above the title come from the last line of the description: `#AIAgents #Sentry #AWS`.

## Studio settings

- Category: Science & Technology
- Language: English; captions: auto, then fix "Nova Pro", "Strands", "MCP", "CloudTrail", "Seer"
- Altered or synthetic content: **Yes** (AI voiceover)
- End screen (last ~14 s, 5:04 onward): Subscribe button + one video or playlist; the outro card leaves the right third clear for them
- Thumbnail: `docs/github-cover.png` works as a first version (1280×640; YouTube will letterbox to 16:9)
- Pinned comment: "What is your AI agent allowed to delete? 👇 Code: https://github.com/simplynadaf/aws-cleanup-agent-sentry-tracing"
