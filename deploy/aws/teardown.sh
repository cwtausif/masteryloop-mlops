#!/usr/bin/env bash
# Stop everything that costs money after a demo:  bash deploy/aws/teardown.sh [--all]
#   default: delete the ECS service and cluster, ECR images, alarms, SNS topic and the log group (the billable parts)
#   --all:   also delete the S3 bucket, the security group, the API key and the IAM roles
set -euo pipefail
export AWS_DEFAULT_REGION="${AWS_REGION:-ap-south-1}"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="masteryloop-${ACCOUNT}-${AWS_DEFAULT_REGION}"

echo "== ECS service and cluster"
aws ecs update-service --cluster masteryloop --service masteryloop-api --desired-count 0 >/dev/null 2>&1 || true
aws ecs delete-service --cluster masteryloop --service masteryloop-api --force >/dev/null 2>&1 || true
aws ecs wait services-inactive --cluster masteryloop --services masteryloop-api 2>/dev/null || true
aws ecs delete-cluster --cluster masteryloop >/dev/null 2>&1 || true

echo "== ECR repository and images"
aws ecr delete-repository --repository-name masteryloop-api --force >/dev/null 2>&1 || true

echo "== CloudWatch alarms, log group (and its metric filters), SNS topic"
aws cloudwatch delete-alarms --alarm-names masteryloop-api-5xx masteryloop-api-slow masteryloop-api-cpu 2>/dev/null || true
aws logs delete-log-group --log-group-name /ecs/masteryloop-api 2>/dev/null || true
aws sns delete-topic --topic-arn "arn:aws:sns:${AWS_DEFAULT_REGION}:${ACCOUNT}:masteryloop-alerts" 2>/dev/null || true

if [ "${1:-}" = "--all" ]; then
  echo "== S3 bucket ${BUCKET} (all versions)"
  aws s3api delete-objects --bucket "$BUCKET" --delete "$(aws s3api list-object-versions --bucket "$BUCKET" \
    --output json --query '{Objects: Versions[].{Key:Key,VersionId:VersionId}}')" >/dev/null 2>&1 || true
  aws s3 rb "s3://${BUCKET}" --force 2>/dev/null || true
  echo "== security group, API key, IAM roles"
  VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
  SG=$(aws ec2 describe-security-groups --filters Name=group-name,Values=masteryloop-api "Name=vpc-id,Values=${VPC}" \
    --query 'SecurityGroups[0].GroupId' --output text)
  if [ "$SG" != "None" ]; then aws ec2 delete-security-group --group-id "$SG" || true; fi
  aws ssm delete-parameter --name /masteryloop/api-key 2>/dev/null || true
  aws ssm delete-parameter --name /masteryloop/ui-password 2>/dev/null || true
  aws ssm delete-parameter --name /masteryloop/session-secret 2>/dev/null || true
  for r in masteryloop-ecs-execution masteryloop-ecs-task masteryloop-github-deploy; do
    for p in $(aws iam list-role-policies --role-name "$r" --query PolicyNames --output text 2>/dev/null); do
      aws iam delete-role-policy --role-name "$r" --policy-name "$p"; done
    for p in $(aws iam list-attached-role-policies --role-name "$r" --query 'AttachedPolicies[].PolicyArn' \
      --output text 2>/dev/null); do aws iam detach-role-policy --role-name "$r" --policy-arn "$p"; done
    aws iam delete-role --role-name "$r" 2>/dev/null || true
  done
fi
echo "Done. The budget alert is kept; delete it in the Billing console if you no longer need it."
