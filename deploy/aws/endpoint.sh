#!/usr/bin/env bash
# Print the public URL of the running MasteryLoop task and check /health.
set -euo pipefail
export AWS_DEFAULT_REGION="${AWS_REGION:-ap-south-1}"
TASK=$(aws ecs list-tasks --cluster masteryloop --service-name masteryloop-api --desired-status RUNNING \
  --query 'taskArns[0]' --output text)
if [ "$TASK" = "None" ]; then echo "No running task."; exit 1; fi
ENI=$(aws ecs describe-tasks --cluster masteryloop --tasks "$TASK" \
  --query "tasks[0].attachments[0].details[?name=='networkInterfaceId'].value" --output text)
IP=$(aws ec2 describe-network-interfaces --network-interface-ids "$ENI" \
  --query 'NetworkInterfaces[0].Association.PublicIp' --output text)
echo "Endpoint: http://${IP}:5000   (reachable only from the IP allowed in the security group)"
curl -sf --max-time 10 "http://${IP}:5000/health" && echo || echo "health check did not answer yet"
