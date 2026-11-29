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
echo "Site:      http://${IP}:5000          (landing page)"
echo "Dashboard: http://${IP}:5000/ui       (sign in as 'teacher'; password in SSM /masteryloop/ui-password)"
echo "API docs:  http://${IP}:5000/docs     (Swagger UI)"
echo "The IP changes whenever the task restarts or redeploys; run this script again to get the new one."
curl -sf --max-time 10 "http://${IP}:5000/health" && echo || echo "health check did not answer yet"
