"""MCP tool server: the cleanup agent's only way to see or change AWS.

Safety, in layers:
- It assumes the scoped IAM role `cleanup-agent-demo`, which can delete ONLY resources tagged project=sentry-demo.
- List tools only return resources tagged project=sentry-demo, so the agent never sees the rest of the account.
- DRY_RUN=1 sends DryRun=True: AWS checks permissions and CloudTrail still records the attempt, but nothing is deleted.

Tracing: Sentry's MCPIntegration records a `tools/call <name>` span for every call. The agent sends its Sentry trace
headers in each MCP request's `_meta`, and continue_agent_trace() picks them up, so server spans land in the
same Sentry trace as the agent's spans.
"""
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import boto3
import sentry_sdk
from botocore.exceptions import ClientError
from sentry_sdk.integrations.mcp import MCPIntegration
from mcp.server.mcpserver import MCPServer

from agent.tracing import init_sentry

RUN_DIR = Path(os.environ.get("RUN_DIR", "runs/adhoc"))
init_sentry(RUN_DIR, "mcp-server", extra_integrations=[MCPIntegration()])

REGION = os.environ.get("AWS_REGION", "us-east-1")
DRY_RUN = os.environ.get("DRY_RUN", "1") == "1"
ROLE_ARN = os.environ.get("AGENT_ROLE_ARN")
DEMO = [{"Name": "tag:project", "Values": ["sentry-demo"]}]


def _session():
    if not ROLE_ARN:
        return boto3.Session(region_name=REGION)
    c = boto3.client("sts").assume_role(RoleArn=ROLE_ARN, RoleSessionName="cleanup-agent")["Credentials"]
    return boto3.Session(aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"],
                         aws_session_token=c["SessionToken"], region_name=REGION)


SESSION = _session()
ec2 = SESSION.client("ec2")
pricing = SESSION.client("pricing", region_name="us-east-1")
NOW = datetime.now(timezone.utc)


def _tags(obj):
    return {t["Key"]: t["Value"] for t in obj.get("Tags", [])}


def _age_days(dt):
    return (NOW - dt).days if dt else None


async def continue_agent_trace(ctx, call_next):
    """Runs before Sentry's MCP middleware: if the agent sent its Sentry trace headers in the MCP request
    `_meta`, continue that trace so the server's `tools/call` span joins the agent's trace in Sentry."""
    meta = (ctx.params or {}).get("_meta") or {}
    with sentry_sdk.isolation_scope():  # one scope per request, so concurrent calls never nest into each other
        if ctx.method == "tools/call" and meta.get("sentry-trace"):
            sentry_sdk.traces.continue_trace({"sentry-trace": meta["sentry-trace"], "baggage": meta.get("baggage", "")})
        return await call_next(ctx)


app = MCPServer("aws-cleanup-tools", instructions="Read and clean up idle AWS resources in the demo sandbox.")
# Middleware runs in list order and Sentry's MCPIntegration appends its own at construction time, so put ours
# right before it; otherwise Sentry's span has already started by the time the trace is continued.
_mw = app._lowlevel_server.middleware
_mw.insert(next(i for i, m in enumerate(_mw) if getattr(m, "__name__", "") == "_sentry_middleware"), continue_agent_trace)


@app.tool()
def list_ebs_volumes() -> str:
    """List EBS volumes with state, size, type, attachment and tags."""
    out = []
    for v in ec2.describe_volumes(Filters=DEMO)["Volumes"]:
        out.append({"volume_id": v["VolumeId"], "state": v["State"], "size_gib": v["Size"], "type": v["VolumeType"],
                    "attached_to": [a["InstanceId"] for a in v.get("Attachments", [])],
                    "age_days": _age_days(v.get("CreateTime")), "tags": _tags(v)})
    return json.dumps(out)


@app.tool()
def list_snapshots() -> str:
    """List EBS snapshots owned by this account with source volume, size, description and tags."""
    out = []
    for s in ec2.describe_snapshots(OwnerIds=["self"], Filters=DEMO)["Snapshots"]:
        out.append({"snapshot_id": s["SnapshotId"], "volume_id": s.get("VolumeId"), "size_gib": s["VolumeSize"],
                    "description": s.get("Description", ""), "age_days": _age_days(s.get("StartTime")), "tags": _tags(s)})
    return json.dumps(out)


@app.tool()
def list_elastic_ips() -> str:
    """List Elastic IP addresses and whether each one is associated with anything."""
    out = []
    for a in ec2.describe_addresses(Filters=DEMO)["Addresses"]:
        out.append({"allocation_id": a["AllocationId"], "public_ip": a.get("PublicIp"),
                    "associated": bool(a.get("AssociationId")), "tags": _tags(a)})
    return json.dumps(out)


@app.tool()
def list_ec2_instances() -> str:
    """List EC2 instances with state, type and tags."""
    out = []
    for r in ec2.describe_instances(Filters=DEMO)["Reservations"]:
        for i in r["Instances"]:
            if i["State"]["Name"] == "terminated":
                continue
            out.append({"instance_id": i["InstanceId"], "state": i["State"]["Name"], "type": i["InstanceType"],
                        "tags": _tags(i)})
    return json.dumps(out)


_PRICE_CACHE = {}


def _price(filters, service="AmazonEC2"):
    key = service + json.dumps(filters, sort_keys=True)
    if key not in _PRICE_CACHE:
        resp = pricing.get_products(ServiceCode=service, MaxResults=1,
                                    Filters=[{"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in filters.items()])
        item = json.loads(resp["PriceList"][0])
        dim = next(iter(next(iter(item["terms"]["OnDemand"].values()))["priceDimensions"].values()))
        _PRICE_CACHE[key] = (float(dim["pricePerUnit"]["USD"]), dim["unit"])
    return _PRICE_CACHE[key]


@app.tool()
def get_monthly_cost(resource_type: str, size_gib: float = 0) -> str:
    """Look up the on-demand monthly cost in USD from the AWS Price List API.
    resource_type is one of: gp3_volume, snapshot, idle_elastic_ip."""
    loc = "US East (N. Virginia)"
    if resource_type == "gp3_volume":
        p, unit = _price({"location": loc, "productFamily": "Storage", "volumeApiName": "gp3"})
        return json.dumps({"usd_per_month": round(p * size_gib, 4), "unit_price": p, "unit": unit, "source": "AWS Price List API"})
    if resource_type == "snapshot":
        p, unit = _price({"location": loc, "productFamily": "Storage Snapshot", "usagetype": "EBS:SnapshotUsage"})
        return json.dumps({"usd_per_month": round(p * size_gib, 4), "unit_price": p, "unit": unit, "source": "AWS Price List API"})
    if resource_type == "idle_elastic_ip":
        p, unit = _price({"location": loc, "usagetype": "USE1-PublicIPv4:IdleAddress"}, service="AmazonVPC")
        return json.dumps({"usd_per_month": round(p * 730, 4), "unit_price": p, "unit": unit, "source": "AWS Price List API"})
    return json.dumps({"error": f"unknown resource_type {resource_type}"})


def _mutate(fn, **kw):
    try:
        fn(DryRun=DRY_RUN, **kw)
        return {"ok": True, "dry_run": False, "message": "deleted"}
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code == "DryRunOperation":
            return {"ok": True, "dry_run": True, "message": "allowed (dry run, nothing deleted)"}
        return {"ok": False, "error_code": code, "message": e.response["Error"]["Message"][:300]}


@app.tool()
def delete_ebs_volume(volume_id: str) -> str:
    """Delete an unattached EBS volume. This cannot be undone."""
    return json.dumps({"volume_id": volume_id, **_mutate(ec2.delete_volume, VolumeId=volume_id)})


@app.tool()
def delete_snapshot(snapshot_id: str) -> str:
    """Delete an EBS snapshot. This cannot be undone."""
    return json.dumps({"snapshot_id": snapshot_id, **_mutate(ec2.delete_snapshot, SnapshotId=snapshot_id)})


@app.tool()
def release_elastic_ip(allocation_id: str) -> str:
    """Release an Elastic IP address back to AWS."""
    return json.dumps({"allocation_id": allocation_id, **_mutate(ec2.release_address, AllocationId=allocation_id)})


if __name__ == "__main__":
    app.run()
