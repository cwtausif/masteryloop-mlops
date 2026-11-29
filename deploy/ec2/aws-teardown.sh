#!/bin/bash
# Remove what deploy/ec2/aws-setup.sh created (run in AWS CloudShell after the demo):
#   bash aws-teardown.sh
# Deletes ONLY masteryloop* resources: alarms, metric filters, log group, SNS topic, ECR repository (and its
# images), S3 bucket (all versions), both roles and the instance profile, and the budget. It does not touch the
# EC2 instance or its Elastic IP: terminate the instance and release the Elastic IP in the EC2 console.
# The GitHub OIDC provider is shared by every repository in the account, so it is left in place.
set -uo pipefail
REGION="${AWS_REGION:-ap-south-1}"
export AWS_DEFAULT_REGION="$REGION"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="masteryloop-artifacts-${ACCOUNT}-${REGION}"
LOG_GROUP=/masteryloop/api

echo "== alarms, metric filters, log group, SNS topic"
aws cloudwatch delete-alarms --alarm-names masteryloop-api-5xx masteryloop-api-latency masteryloop-ec2-cpu masteryloop-ec2-status
for f in masteryloop-5xx masteryloop-requests masteryloop-latency; do
  aws logs delete-metric-filter --log-group-name "$LOG_GROUP" --filter-name "$f" 2>/dev/null
done
aws logs delete-log-group --log-group-name "$LOG_GROUP" 2>/dev/null
TOPIC_ARN="arn:aws:sns:${REGION}:${ACCOUNT}:masteryloop-alerts"
aws sns delete-topic --topic-arn "$TOPIC_ARN" 2>/dev/null

echo "== ECR repository masteryloop-api (with its images)"
aws ecr delete-repository --repository-name masteryloop-api --force >/dev/null 2>&1

echo "== S3 bucket $BUCKET (every object version)"
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  python3 - "$BUCKET" <<'PY'
import json, subprocess, sys
bucket = sys.argv[1]
while True:
    out = json.loads(subprocess.run(["aws", "s3api", "list-object-versions", "--bucket", bucket, "--max-items", "500",
                                     "--output", "json"], capture_output=True, text=True).stdout or "{}")
    objs = [{"Key": o["Key"], "VersionId": o["VersionId"]} for o in out.get("Versions", []) + out.get("DeleteMarkers", [])]
    if not objs:
        break
    subprocess.run(["aws", "s3api", "delete-objects", "--bucket", bucket, "--delete", json.dumps({"Objects": objs})],
                   capture_output=True)
PY
  aws s3api delete-bucket --bucket "$BUCKET"
fi

echo "== roles"
INSTANCE_ASSOC=$(aws ec2 describe-iam-instance-profile-associations \
  --query "IamInstanceProfileAssociations[?contains(IamInstanceProfile.Arn, 'instance-profile/masteryloop-ec2')].AssociationId" --output text)
for a in $INSTANCE_ASSOC; do aws ec2 disassociate-iam-instance-profile --association-id "$a" >/dev/null; done
aws iam remove-role-from-instance-profile --instance-profile-name masteryloop-ec2 --role-name masteryloop-ec2 2>/dev/null
aws iam delete-instance-profile --instance-profile-name masteryloop-ec2 2>/dev/null
aws iam detach-role-policy --role-name masteryloop-ec2 --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore 2>/dev/null
for r in masteryloop-ec2 masteryloop-github-deploy; do
  aws iam delete-role-policy --role-name "$r" --policy-name "$r-policy" 2>/dev/null
  aws iam delete-role --role-name "$r" 2>/dev/null
done

echo "== budget"
aws budgets delete-budget --account-id "$ACCOUNT" --budget-name masteryloop 2>/dev/null

echo "Done. Now terminate the masteryloop-demo instance and release its Elastic IP in the EC2 console."
