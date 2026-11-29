#!/usr/bin/env bash
# One-time AWS setup for MasteryLoop. Run from the repo root in WSL/Ubuntu or macOS:
#
#   BUDGET_EMAIL=you@example.com bash deploy/aws/setup.sh
#   BUDGET_EMAIL=you@example.com ALLOW_FROM=me bash deploy/aws/setup.sh   # only your current IP can connect
#
# Needs: AWS CLI v2 logged in as your IAM admin user (aws configure), Docker running, and a trained
# model in models/production/ (dvc pull or dvc repro). Safe to re-run: existing resources are kept.
#
# Creates (smallest practical sizes):
#   budget alert, private S3 bucket, ECR repository (scan on push), CloudWatch log group (14 days),
#   CloudWatch alarms (5xx errors, slow requests, CPU) emailing BUDGET_EMAIL through SNS,
#   API key, dashboard password and session secret in SSM Parameter Store, two ECS task roles,
#   GitHub OIDC deploy role (least privilege), ECS Fargate cluster + service (0.5 vCPU / 1 GB, 1 task),
#   security group on port 5000: open to anyone (default, for demos) or only your IP (ALLOW_FROM=me).
set -euo pipefail

REGION="${AWS_REGION:-ap-south-1}"
GITHUB_REPO="${GITHUB_REPO:-cwtausif/masteryloop-mlops}"
BUDGET_USD="${BUDGET_USD:-10}"
ALLOW_FROM="${ALLOW_FROM:-anywhere}"   # anywhere | me
: "${BUDGET_EMAIL:?set BUDGET_EMAIL to the address that should get budget alerts}"

export AWS_DEFAULT_REGION="$REGION"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="masteryloop-${ACCOUNT}-${REGION}"
CLUSTER=masteryloop
SERVICE=masteryloop-api
REPO_NAME=masteryloop-api
LOG_GROUP=/ecs/masteryloop-api
HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

say() { printf '\n== %s\n' "$*"; }
fill() {  # replace placeholders in a policy template
  sed -e "s/ACCOUNT_ID/${ACCOUNT}/g" -e "s/REGION/${REGION}/g" -e "s/BUCKET/${BUCKET}/g" \
      -e "s#GITHUB_REPO#${GITHUB_REPO}#g" "$1" > "$TMP/$(basename "$1")"
  echo "file://$TMP/$(basename "$1")"
}

say "Account ${ACCOUNT}, region ${REGION}"

say "1. Monthly budget alert (${BUDGET_USD} USD at 80%)"
if ! aws budgets describe-budget --account-id "$ACCOUNT" --budget-name masteryloop >/dev/null 2>&1; then
  aws budgets create-budget --account-id "$ACCOUNT" \
    --budget "{\"BudgetName\":\"masteryloop\",\"BudgetLimit\":{\"Amount\":\"${BUDGET_USD}\",\"Unit\":\"USD\"},\"TimeUnit\":\"MONTHLY\",\"BudgetType\":\"COST\"}" \
    --notifications-with-subscribers "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":80,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"${BUDGET_EMAIL}\"}]}]"
fi

say "2. Private S3 bucket ${BUCKET} (models and graded evidence)"
if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  if [ "$REGION" = "us-east-1" ]; then
    aws s3api create-bucket --bucket "$BUCKET"
  else
    aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration "LocationConstraint=${REGION}"
  fi
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
aws s3 cp models/production/mastery_model.joblib "s3://${BUCKET}/models/mastery/production/mastery_model.joblib"

say "3. ECR repository (images scanned on push, only the last 10 kept)"
aws ecr describe-repositories --repository-names "$REPO_NAME" >/dev/null 2>&1 || \
  aws ecr create-repository --repository-name "$REPO_NAME" --image-scanning-configuration scanOnPush=true >/dev/null
aws ecr put-lifecycle-policy --repository-name "$REPO_NAME" --lifecycle-policy-text \
  '{"rules":[{"rulePriority":1,"description":"keep last 10","selection":{"tagStatus":"any","countType":"imageCountMoreThan","countNumber":10},"action":{"type":"expire"}}]}' >/dev/null

say "4. CloudWatch log group (14-day retention)"
aws logs create-log-group --log-group-name "$LOG_GROUP" 2>/dev/null || true
aws logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days 14

say "4b. CloudWatch alarms -> SNS email (confirm the subscription email you receive)"
# The API writes one JSON line per request ({"status": ..., "latency_ms": ...}); metric filters turn
# those lines into CloudWatch metrics, and alarms on them email the team.
TOPIC_ARN=$(aws sns create-topic --name masteryloop-alerts --query TopicArn --output text)
aws sns subscribe --topic-arn "$TOPIC_ARN" --protocol email --notification-endpoint "$BUDGET_EMAIL" >/dev/null
# shellcheck disable=SC2016  # $.field is CloudWatch filter syntax, not shell
aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name api-5xx \
  --filter-pattern '{ $.status >= 500 }' \
  --metric-transformations metricName=Api5xxErrors,metricNamespace=MasteryLoop,metricValue=1,defaultValue=0
# shellcheck disable=SC2016  # $.field is CloudWatch filter syntax, not shell
aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name api-slow \
  --filter-pattern '{ $.latency_ms > 2000 }' \
  --metric-transformations metricName=ApiSlowRequests,metricNamespace=MasteryLoop,metricValue=1,defaultValue=0
aws cloudwatch put-metric-alarm --alarm-name masteryloop-api-5xx \
  --alarm-description "5 or more server errors in 5 minutes. Runbook: check /ecs/masteryloop-api logs, then roll back (README)." \
  --namespace MasteryLoop --metric-name Api5xxErrors --statistic Sum --period 300 --evaluation-periods 1 \
  --threshold 5 --comparison-operator GreaterThanOrEqualToThreshold --treat-missing-data notBreaching \
  --alarm-actions "$TOPIC_ARN"
aws cloudwatch put-metric-alarm --alarm-name masteryloop-api-slow \
  --alarm-description "10 or more requests slower than 2 s in 5 minutes. Runbook: check CPU and task count." \
  --namespace MasteryLoop --metric-name ApiSlowRequests --statistic Sum --period 300 --evaluation-periods 1 \
  --threshold 10 --comparison-operator GreaterThanOrEqualToThreshold --treat-missing-data notBreaching \
  --alarm-actions "$TOPIC_ARN"
aws cloudwatch put-metric-alarm --alarm-name masteryloop-api-cpu \
  --alarm-description "ECS service CPU above 80% for 10 minutes. Runbook: scale out or raise task size." \
  --namespace AWS/ECS --metric-name CPUUtilization --dimensions Name=ClusterName,Value="$CLUSTER" Name=ServiceName,Value="$SERVICE" \
  --statistic Average --period 300 --evaluation-periods 2 --threshold 80 \
  --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching --alarm-actions "$TOPIC_ARN"

say "5. API key in SSM Parameter Store (encrypted)"
if ! aws ssm get-parameter --name /masteryloop/api-key >/dev/null 2>&1; then
  API_KEY=$(openssl rand -hex 24)
  aws ssm put-parameter --name /masteryloop/api-key --type SecureString --value "$API_KEY" >/dev/null
  echo "   New API key (store it in your password manager; it is not shown again): ${API_KEY}"
fi

say "5b. Dashboard sign-in password and session secret in SSM (encrypted)"
if ! aws ssm get-parameter --name /masteryloop/ui-password >/dev/null 2>&1; then
  UI_PASSWORD=$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | cut -c1-16)
  aws ssm put-parameter --name /masteryloop/ui-password --type SecureString --value "$UI_PASSWORD" >/dev/null
  echo "   Dashboard sign-in: username 'teacher', password ${UI_PASSWORD}"
  echo "   (read it again later: aws ssm get-parameter --name /masteryloop/ui-password --with-decryption --query Parameter.Value --output text)"
fi
if ! aws ssm get-parameter --name /masteryloop/session-secret >/dev/null 2>&1; then
  aws ssm put-parameter --name /masteryloop/session-secret --type SecureString --value "$(openssl rand -hex 32)" >/dev/null
fi

say "6. IAM roles"
role() {  # name, trust file, inline policy file (optional), managed policy ARN (optional)
  aws iam get-role --role-name "$1" >/dev/null 2>&1 || \
    aws iam create-role --role-name "$1" --assume-role-policy-document "$(fill "$2")" >/dev/null
  [ -n "${3:-}" ] && aws iam put-role-policy --role-name "$1" --policy-name "$1-policy" \
    --policy-document "$(fill "$3")"
  [ -n "${4:-}" ] && aws iam attach-role-policy --role-name "$1" --policy-arn "$4"
  return 0
}
role masteryloop-ecs-execution "$HERE/iam/ecs-tasks-trust.json" "$HERE/iam/execution-role-policy.json" \
  arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
role masteryloop-ecs-task "$HERE/iam/ecs-tasks-trust.json" "$HERE/iam/task-role-policy.json"
OIDC_ARN="arn:aws:iam::${ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" >/dev/null 2>&1 || \
  aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 >/dev/null
role masteryloop-github-deploy "$HERE/iam/github-oidc-trust.json" "$HERE/iam/github-deploy-policy.json"
DEPLOY_ROLE_ARN=$(aws iam get-role --role-name masteryloop-github-deploy --query Role.Arn --output text)
sleep 10  # new roles take a few seconds to become usable

say "7. First image: build locally and push to ECR"
REGISTRY="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"
IMAGE="${REGISTRY}/${REPO_NAME}:initial-$(git rev-parse --short HEAD)"
aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY"
# Fargate runs X86_64 (task-definition.json); build for it explicitly so Apple Silicon Macs work too.
docker build --platform linux/amd64 -f docker/Dockerfile -t "$IMAGE" .
docker push "$IMAGE"

say "8. Network: default VPC, security group on port 5000 (${ALLOW_FROM})"
VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SUBNETS=$(aws ec2 describe-subnets --filters "Name=vpc-id,Values=${VPC}" "Name=default-for-az,Values=true" \
  --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
if [ "$ALLOW_FROM" = "me" ]; then CIDR="$(curl -s https://checkip.amazonaws.com)/32"; else CIDR="0.0.0.0/0"; fi
SG=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=masteryloop-api" "Name=vpc-id,Values=${VPC}" \
  --query 'SecurityGroups[0].GroupId' --output text)
if [ "$SG" = "None" ]; then
  SG=$(aws ec2 create-security-group --group-name masteryloop-api --description "MasteryLoop API" \
    --vpc-id "$VPC" --query GroupId --output text)
fi
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 5000 --cidr "$CIDR" 2>/dev/null || true

say "9. ECS Fargate cluster, task definition and service"
# shellcheck disable=SC2016  # backticks below are JMESPath literals for --query, not shell
aws ecs describe-clusters --clusters "$CLUSTER" --query 'clusters[?status==`ACTIVE`].clusterName' --output text \
  | grep -q "$CLUSTER" || aws ecs create-cluster --cluster-name "$CLUSTER" --capacity-providers FARGATE >/dev/null
sed -e "s/<ACCOUNT_ID>/${ACCOUNT}/g" -e "s/<REGION>/${REGION}/g" -e "s#REPLACED_BY_CI#${IMAGE}#" \
  "$HERE/task-definition.json" > "$TMP/taskdef.json"
TASKDEF=$(aws ecs register-task-definition --cli-input-json "file://$TMP/taskdef.json" \
  --query taskDefinition.taskDefinitionArn --output text)
# shellcheck disable=SC2016
if aws ecs describe-services --cluster "$CLUSTER" --services "$SERVICE" \
     --query 'services[?status==`ACTIVE`].serviceName' --output text | grep -q "$SERVICE"; then
  aws ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --task-definition "$TASKDEF" >/dev/null
else
  aws ecs create-service --cluster "$CLUSTER" --service-name "$SERVICE" --task-definition "$TASKDEF" \
    --desired-count 1 --launch-type FARGATE \
    --deployment-configuration "deploymentCircuitBreaker={enable=true,rollback=true},maximumPercent=200,minimumHealthyPercent=100" \
    --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS}],securityGroups=[${SG}],assignPublicIp=ENABLED}" >/dev/null
fi
echo "   waiting for the service to become stable (a few minutes)..."
aws ecs wait services-stable --cluster "$CLUSTER" --services "$SERVICE"

say "Done"
bash "$HERE/endpoint.sh"
cat <<EOF

Next, in GitHub (repo Settings):
  Secrets and variables > Actions > Secrets:   AWS_ROLE_ARN = ${DEPLOY_ROLE_ARN}
                                                 DAGSHUB_TOKEN = <your DagsHub token> (deploys the DVC model)
  Secrets and variables > Actions > Variables: AWS_REGION = ${REGION}
                                                 DEPLOY_ENABLED = true
  Environments > New environment "production":  add yourself as a required reviewer (manual approval gate)

After the demo:  bash deploy/aws/teardown.sh   (stops everything that costs money)
EOF
