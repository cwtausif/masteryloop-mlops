#!/bin/bash
# One-time AWS setup for the EC2 deployment. Run it in AWS CloudShell (AWS console > CloudShell icon), which
# uses your console sign-in, so no access keys are created or stored anywhere:
#
#   GITHUB_REPO=owner/repo GITHUB_OWNER_ID=123 GITHUB_REPO_ID=456 ALERT_EMAIL=you@example.com bash aws-setup.sh
#
# Optional: INSTANCE_ID (default: the running instance named masteryloop-demo), BUDGET_USD (default 150,
# account-wide monthly budget, email at 80%), AWS_REGION (default ap-south-1).
#
# Creates or updates ONLY resources named masteryloop*; nothing else in the account is touched:
#   budget alert, ECR repository (scan on push, keeps the last 15 images), private encrypted versioned S3
#   bucket for model artifacts, CloudWatch log group (14 days) + metric filters + alarms emailing ALERT_EMAIL,
#   EC2 role (pull from ECR, write logs, Systems Manager), GitHub OIDC deploy role (least privilege, only for
#   GITHUB_REPO's "production" environment). Then it switches the running app to send its logs to CloudWatch.
# Safe to re-run. Undo with deploy/ec2/aws-teardown.sh.
set -euo pipefail

REGION="${AWS_REGION:-ap-south-1}"
: "${GITHUB_REPO:?set GITHUB_REPO=owner/repo (the GitHub repository that deploys)}"
: "${GITHUB_OWNER_ID:?set GITHUB_OWNER_ID to the numeric GitHub owner ID}"
: "${GITHUB_REPO_ID:?set GITHUB_REPO_ID to the numeric GitHub repository ID}"
: "${ALERT_EMAIL:?set ALERT_EMAIL to the address for budget and alarm emails}"
[[ "$GITHUB_REPO" =~ ^[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+$ && "$GITHUB_OWNER_ID" =~ ^[0-9]+$ && "$GITHUB_REPO_ID" =~ ^[0-9]+$ ]] || {
  echo "Invalid GitHub repository name or numeric IDs"; exit 1;
}
GITHUB_OIDC_REPO="${GITHUB_REPO%%/*}@${GITHUB_OWNER_ID}/${GITHUB_REPO#*/}@${GITHUB_REPO_ID}"
BUDGET_USD="${BUDGET_USD:-150}"
export AWS_DEFAULT_REGION="$REGION"

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REPO=masteryloop-api
BUCKET="masteryloop-artifacts-${ACCOUNT}-${REGION}"
LOG_GROUP=/masteryloop/api
EC2_ROLE=masteryloop-ec2
DEPLOY_ROLE=masteryloop-github-deploy
TOPIC=masteryloop-alerts
HERE="$(cd "$(dirname "$0")" && pwd)"

say() { printf '\n== %s\n' "$*"; }

INSTANCE_ID="${INSTANCE_ID:-$(aws ec2 describe-instances \
  --filters Name=tag:Name,Values=masteryloop-demo Name=instance-state-name,Values=running \
  --query 'Reservations[0].Instances[0].InstanceId' --output text)}"
[ "$INSTANCE_ID" != "None" ] || { echo "No running instance named masteryloop-demo; set INSTANCE_ID"; exit 1; }
say "Account $ACCOUNT, region $REGION, instance $INSTANCE_ID, GitHub repo $GITHUB_REPO"

say "1. Monthly budget alert: ${BUDGET_USD} USD, email at 80%"
if ! aws budgets describe-budget --account-id "$ACCOUNT" --budget-name masteryloop >/dev/null 2>&1; then
  aws budgets create-budget --account-id "$ACCOUNT" \
    --budget "{\"BudgetName\":\"masteryloop\",\"BudgetLimit\":{\"Amount\":\"${BUDGET_USD}\",\"Unit\":\"USD\"},\"TimeUnit\":\"MONTHLY\",\"BudgetType\":\"COST\"}" \
    --notifications-with-subscribers "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":80,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"${ALERT_EMAIL}\"}]}]"
fi

say "2. ECR repository $REPO (scan on push, last 15 images kept)"
aws ecr describe-repositories --repository-names "$REPO" >/dev/null 2>&1 || \
  aws ecr create-repository --repository-name "$REPO" --image-scanning-configuration scanOnPush=true \
    --image-tag-mutability MUTABLE >/dev/null
aws ecr put-lifecycle-policy --repository-name "$REPO" --lifecycle-policy-text \
  '{"rules":[{"rulePriority":1,"description":"keep last 15","selection":{"tagStatus":"any","countType":"imageCountMoreThan","countNumber":15},"action":{"type":"expire"}}]}' >/dev/null

say "3. S3 bucket $BUCKET (private, encrypted, versioned) for model artifacts"
if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  if [ "$REGION" = "us-east-1" ]; then aws s3api create-bucket --bucket "$BUCKET" >/dev/null
  else aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration "LocationConstraint=$REGION" >/dev/null; fi
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled

say "4. CloudWatch logs ($LOG_GROUP, 14 days), metrics from the API's JSON request logs, alarms"
aws logs create-log-group --log-group-name "$LOG_GROUP" 2>/dev/null || true
aws logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days 14
aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name masteryloop-5xx \
  --filter-pattern '{ $.event = "request" && $.status >= 500 }' \
  --metric-transformations metricName=Errors5xx,metricNamespace=MasteryLoop,metricValue=1,defaultValue=0
aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name masteryloop-requests \
  --filter-pattern '{ $.event = "request" }' \
  --metric-transformations metricName=Requests,metricNamespace=MasteryLoop,metricValue=1,defaultValue=0
aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name masteryloop-latency \
  --filter-pattern '{ $.event = "request" && $.latency_ms = * }' \
  --metric-transformations 'metricName=LatencyMs,metricNamespace=MasteryLoop,metricValue=$.latency_ms'
TOPIC_ARN=$(aws sns create-topic --name "$TOPIC" --query TopicArn --output text)
if ! aws sns list-subscriptions-by-topic --topic-arn "$TOPIC_ARN" --query 'Subscriptions[].Endpoint' --output text | grep -q "$ALERT_EMAIL"; then
  aws sns subscribe --topic-arn "$TOPIC_ARN" --protocol email --notification-endpoint "$ALERT_EMAIL" >/dev/null
  echo "   Check $ALERT_EMAIL and click 'Confirm subscription' to receive alarm emails."
fi
aws cloudwatch put-metric-alarm --alarm-name masteryloop-api-5xx \
  --alarm-description "More than 5 server errors in 5 minutes. Runbook: CloudWatch Logs Insights on /masteryloop/api, filter status>=500." \
  --namespace MasteryLoop --metric-name Errors5xx --statistic Sum --period 300 --evaluation-periods 1 \
  --threshold 5 --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching --alarm-actions "$TOPIC_ARN"
aws cloudwatch put-metric-alarm --alarm-name masteryloop-api-latency \
  --alarm-description "Average request latency above 2 s for 15 minutes. Runbook: check CPU, recent deploys, slow endpoints in the logs." \
  --namespace MasteryLoop --metric-name LatencyMs --statistic Average --period 300 --evaluation-periods 3 \
  --threshold 2000 --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching --alarm-actions "$TOPIC_ARN"
aws cloudwatch put-metric-alarm --alarm-name masteryloop-ec2-cpu \
  --alarm-description "Instance CPU above 80% for 15 minutes." \
  --namespace AWS/EC2 --metric-name CPUUtilization --dimensions "Name=InstanceId,Value=$INSTANCE_ID" \
  --statistic Average --period 300 --evaluation-periods 3 --threshold 80 \
  --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching --alarm-actions "$TOPIC_ARN"
aws cloudwatch put-metric-alarm --alarm-name masteryloop-ec2-status \
  --alarm-description "EC2 status check failed." \
  --namespace AWS/EC2 --metric-name StatusCheckFailed --dimensions "Name=InstanceId,Value=$INSTANCE_ID" \
  --statistic Maximum --period 60 --evaluation-periods 2 --threshold 1 \
  --comparison-operator GreaterThanOrEqualToThreshold --treat-missing-data notBreaching --alarm-actions "$TOPIC_ARN"

say "5. EC2 role $EC2_ROLE: pull from ECR, write CloudWatch logs, read the artifact bucket, Systems Manager"
cat > /tmp/ml-ec2-trust.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
cat > /tmp/ml-ec2-policy.json <<EOF
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":"ecr:GetAuthorizationToken","Resource":"*"},
 {"Effect":"Allow","Action":["ecr:BatchGetImage","ecr:GetDownloadUrlForLayer","ecr:BatchCheckLayerAvailability"],
  "Resource":"arn:aws:ecr:${REGION}:${ACCOUNT}:repository/${REPO}"},
 {"Effect":"Allow","Action":["logs:CreateLogStream","logs:PutLogEvents","logs:DescribeLogStreams"],
  "Resource":["arn:aws:logs:${REGION}:${ACCOUNT}:log-group:${LOG_GROUP}","arn:aws:logs:${REGION}:${ACCOUNT}:log-group:${LOG_GROUP}:*"]},
 {"Effect":"Allow","Action":["s3:GetObject","s3:ListBucket"],"Resource":["arn:aws:s3:::${BUCKET}","arn:aws:s3:::${BUCKET}/*"]}
]}
EOF
aws iam get-role --role-name "$EC2_ROLE" >/dev/null 2>&1 || \
  aws iam create-role --role-name "$EC2_ROLE" --assume-role-policy-document file:///tmp/ml-ec2-trust.json >/dev/null
aws iam put-role-policy --role-name "$EC2_ROLE" --policy-name "$EC2_ROLE-policy" --policy-document file:///tmp/ml-ec2-policy.json
aws iam attach-role-policy --role-name "$EC2_ROLE" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam get-instance-profile --instance-profile-name "$EC2_ROLE" >/dev/null 2>&1 || {
  aws iam create-instance-profile --instance-profile-name "$EC2_ROLE" >/dev/null
  aws iam add-role-to-instance-profile --instance-profile-name "$EC2_ROLE" --role-name "$EC2_ROLE"
  sleep 10
}
# shellcheck disable=SC2016  # backticks are a JMESPath literal for --query, not shell
ATTACHED=$(aws ec2 describe-iam-instance-profile-associations --filters "Name=instance-id,Values=$INSTANCE_ID" \
  --query 'IamInstanceProfileAssociations[?State==`associated`].IamInstanceProfile.Arn' --output text)
if [ -z "$ATTACHED" ]; then
  aws ec2 associate-iam-instance-profile --instance-id "$INSTANCE_ID" --iam-instance-profile "Name=$EC2_ROLE" >/dev/null
elif [[ "$ATTACHED" != *"instance-profile/$EC2_ROLE" ]]; then
  echo "The instance already has another role ($ATTACHED); not replacing it. Attach $EC2_ROLE by hand if intended."; exit 1
fi

say "6. GitHub deploy role $DEPLOY_ROLE (OIDC, only $GITHUB_REPO environment 'production')"
OIDC_ARN="arn:aws:iam::${ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" >/dev/null 2>&1 || \
  aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 >/dev/null
cat > /tmp/ml-gh-trust.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Federated":"${OIDC_ARN}"},
 "Action":["sts:AssumeRoleWithWebIdentity","sts:TagSession"],
 "Condition":{"StringEquals":{"token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
   "token.actions.githubusercontent.com:sub":"repo:${GITHUB_OIDC_REPO}:environment:production"}}}]}
EOF
cat > /tmp/ml-gh-policy.json <<EOF
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":"ecr:GetAuthorizationToken","Resource":"*"},
 {"Effect":"Allow","Action":["ecr:BatchCheckLayerAvailability","ecr:InitiateLayerUpload","ecr:UploadLayerPart",
   "ecr:CompleteLayerUpload","ecr:PutImage","ecr:BatchGetImage","ecr:DescribeImages","ecr:DescribeImageScanFindings"],
  "Resource":"arn:aws:ecr:${REGION}:${ACCOUNT}:repository/${REPO}"},
 {"Effect":"Allow","Action":"ssm:SendCommand","Resource":[
   "arn:aws:ssm:${REGION}::document/AWS-RunShellScript","arn:aws:ec2:${REGION}:${ACCOUNT}:instance/${INSTANCE_ID}"]},
 {"Effect":"Allow","Action":["ssm:GetCommandInvocation","ssm:ListCommandInvocations"],"Resource":"*"},
 {"Effect":"Allow","Action":["s3:PutObject","s3:GetObject","s3:ListBucket"],
  "Resource":["arn:aws:s3:::${BUCKET}","arn:aws:s3:::${BUCKET}/*"]}
]}
EOF
if aws iam get-role --role-name "$DEPLOY_ROLE" >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name "$DEPLOY_ROLE" --policy-document file:///tmp/ml-gh-trust.json
else
  aws iam create-role --role-name "$DEPLOY_ROLE" --assume-role-policy-document file:///tmp/ml-gh-trust.json >/dev/null
fi
aws iam put-role-policy --role-name "$DEPLOY_ROLE" --policy-name "$DEPLOY_ROLE-policy" --policy-document file:///tmp/ml-gh-policy.json
DEPLOY_ROLE_ARN=$(aws iam get-role --role-name "$DEPLOY_ROLE" --query Role.Arn --output text)

say "7. Send the app's logs to CloudWatch (waits for the instance to register with Systems Manager)"
for i in $(seq 1 40); do
  ONLINE=$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$INSTANCE_ID" \
    --query 'InstanceInformationList[0].PingStatus' --output text 2>/dev/null || true)
  [ "$ONLINE" = "Online" ] && break
  [ "$i" = 1 ] && echo "   waiting for the SSM agent to pick up the new role (usually 1-5 minutes)..."
  sleep 15
done
if [ "$ONLINE" = "Online" ] && [ -f "$HERE/remote-deploy.sh" ]; then
  CURRENT_IMAGE="${CURRENT_IMAGE:-tausifharaj/masteryloop-api:latest}"
  PARAMS=$(python3 "$HERE/ssm_params.py" "$CURRENT_IMAGE" "$REGION" "$HERE/remote-deploy.sh")
  CMD=$(aws ssm send-command --instance-ids "$INSTANCE_ID" --document-name AWS-RunShellScript \
    --comment "masteryloop: send logs to CloudWatch" --parameters "$PARAMS" --query Command.CommandId --output text)
  aws ssm wait command-executed --command-id "$CMD" --instance-id "$INSTANCE_ID" || true
  aws ssm get-command-invocation --command-id "$CMD" --instance-id "$INSTANCE_ID" \
    --query '[Status,StandardOutputContent,StandardErrorContent]' --output text | tail -20
else
  echo "   The instance is not online in Systems Manager yet (or remote-deploy.sh is not next to this script)."
  echo "   That's fine: the first GitHub deploy will switch the logging over. Re-running this script also does it."
fi

say "Done. Put these in GitHub (repo Settings):"
cat <<EOF
  Secrets and variables > Actions > Secrets:    AWS_ROLE_ARN    = ${DEPLOY_ROLE_ARN}
  Secrets and variables > Actions > Variables:  AWS_REGION      = ${REGION}
                                                EC2_INSTANCE_ID = ${INSTANCE_ID}
                                                S3_BUCKET       = ${BUCKET}
                                                DEPLOY_ENABLED  = true
  Environments > New environment "production":   add yourself as a Required reviewer (manual approval gate)

  ECR:  ${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/${REPO}
  Logs: CloudWatch > Log groups > ${LOG_GROUP}      Alarms: CloudWatch > Alarms (masteryloop-*)
EOF
