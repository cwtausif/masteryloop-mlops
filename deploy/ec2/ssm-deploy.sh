#!/bin/bash
# Deploy one image to the EC2 instance through AWS Systems Manager Run Command (used by CI and rollback).
#   EC2_INSTANCE_ID=i-... AWS_REGION=ap-south-1 bash deploy/ec2/ssm-deploy.sh <image>
# Prints the instance's output and fails if the deploy (or its automatic rollback) failed.
set -euo pipefail
IMAGE="${1:?usage: ssm-deploy.sh <image>}"
: "${EC2_INSTANCE_ID:?set EC2_INSTANCE_ID}"
REGION="${AWS_REGION:-ap-south-1}"
HERE="$(cd "$(dirname "$0")" && pwd)"

PARAMS=$(python3 "$HERE/ssm_params.py" "$IMAGE" "$REGION" "$HERE/remote-deploy.sh")
CMD=$(aws ssm send-command --region "$REGION" --instance-ids "$EC2_INSTANCE_ID" --document-name AWS-RunShellScript \
  --comment "masteryloop deploy ${IMAGE##*:}" --parameters "$PARAMS" --query Command.CommandId --output text)
echo "SSM command $CMD: deploying $IMAGE to $EC2_INSTANCE_ID"
for _ in $(seq 1 90); do
  STATUS=$(aws ssm get-command-invocation --region "$REGION" --command-id "$CMD" --instance-id "$EC2_INSTANCE_ID" \
    --query Status --output text 2>/dev/null || echo Pending)
  case "$STATUS" in Pending|InProgress|Delayed) sleep 10 ;; *) break ;; esac
done
aws ssm get-command-invocation --region "$REGION" --command-id "$CMD" --instance-id "$EC2_INSTANCE_ID" \
  --query '[StandardOutputContent,StandardErrorContent]' --output text | tail -30
echo "Status: $STATUS"
[ "$STATUS" = "Success" ]
