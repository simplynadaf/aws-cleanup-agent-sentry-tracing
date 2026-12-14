#!/usr/bin/env bash
# Deletes everything tagged project=sentry-demo. Safe to run repeatedly.
set -uo pipefail
REGION="${AWS_REGION:-us-east-1}"; F="Name=tag:project,Values=sentry-demo"
for i in $(aws ec2 describe-instances --region $REGION --filters $F Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].InstanceId' --output text); do
  aws ec2 terminate-instances --region $REGION --instance-ids $i >/dev/null && aws ec2 wait instance-terminated --region $REGION --instance-ids $i; done
for s in $(aws ec2 describe-snapshots --region $REGION --owner-ids self --filters $F --query 'Snapshots[].SnapshotId' --output text); do aws ec2 delete-snapshot --region $REGION --snapshot-id $s; done
for v in $(aws ec2 describe-volumes --region $REGION --filters $F --query 'Volumes[].VolumeId' --output text); do aws ec2 delete-volume --region $REGION --volume-id $v; done
for a in $(aws ec2 describe-addresses --region $REGION --filters $F --query 'Addresses[].AllocationId' --output text); do aws ec2 release-address --region $REGION --allocation-id $a; done
echo "Teardown done."
