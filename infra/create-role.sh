#!/usr/bin/env bash
# Scoped role the MCP tool server assumes. It can read inventory and delete ONLY project=sentry-demo resources.
set -euo pipefail
ACCT=$(aws sts get-caller-identity --query Account --output text)
ME=$(aws sts get-caller-identity --query Arn --output text)
aws iam create-role --role-name cleanup-agent-demo --max-session-duration 3600 \
  --assume-role-policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Principal\":{\"AWS\":\"$ME\"},\"Action\":\"sts:AssumeRole\"}]}" \
  --tags Key=project,Value=sentry-demo >/dev/null 2>&1 || echo "role exists"
aws iam put-role-policy --role-name cleanup-agent-demo --policy-name demo-scope \
  --policy-document file://"$(dirname "$0")/agent-role-policy.json"
echo "arn:aws:iam::$ACCT:role/cleanup-agent-demo"
