#!/bin/bash
# Runs ON the EC2 instance (as root, through AWS Systems Manager Run Command) to deploy one image.
# Sent by GitHub Actions (ci.yml deploy job, rollback.yml) and by aws-setup.sh. Needs IMAGE=<image ref>.
#
#   1. log in to ECR (when the image is in ECR) and pull the image
#   2. remember the image that was running, so it can be restored
#   3. (re)write the systemd service: container logs go to CloudWatch Logs (/masteryloop/api)
#   4. restart and wait for /health; if the new version is unhealthy, roll back to the previous image
set -euo pipefail
: "${IMAGE:?set IMAGE to the image to deploy}"
REGION="${REGION:-ap-south-1}"
LOG_GROUP="${LOG_GROUP:-/masteryloop/api}"
DIR=/opt/masteryloop

ecr_login() {  # no-op for Docker Hub images
  local registry="${1%%/*}"
  case "$registry" in
    *.dkr.ecr.*.amazonaws.com)
      aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$registry" ;;
  esac
}

ecr_login "$IMAGE"
docker pull "$IMAGE"

current="$(cat "$DIR/image" 2>/dev/null || true)"
if [ -z "$current" ]; then  # first run on a server set up by user-data.sh: ask Docker what is running
  current="$(docker inspect --format '{{.Config.Image}}' masteryloop 2>/dev/null || true)"
fi
if [ -n "$current" ] && [ "$current" != "$IMAGE" ]; then
  echo "$current" > "$DIR/image.previous"
fi
echo "$IMAGE" > "$DIR/image"

# Pull helper used on every (re)start, so a reboot keeps working with ECR's short-lived login.
cat > "$DIR/pull.sh" <<EOF
#!/bin/bash
IMAGE="\$(cat $DIR/image)"
case "\${IMAGE%%/*}" in *.dkr.ecr.*.amazonaws.com)
  aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin "\${IMAGE%%/*}" ;;
esac
docker pull "\$IMAGE" || true
EOF
chmod 755 "$DIR/pull.sh"

cat > /etc/systemd/system/masteryloop.service <<EOF
[Unit]
Description=MasteryLoop
After=docker.service network-online.target
Requires=docker.service
Wants=network-online.target

[Service]
Restart=always
RestartSec=5
ExecStartPre=-/usr/bin/docker rm -f masteryloop
ExecStartPre=-$DIR/pull.sh
# (\$\$ is a literal \$ for systemd; the image name is read from $DIR/image at every start)
ExecStart=/bin/sh -c 'exec /usr/bin/docker run --name masteryloop -p 80:5000 --env-file $DIR/env --log-driver awslogs --log-opt awslogs-region=$REGION --log-opt awslogs-group=$LOG_GROUP --log-opt awslogs-stream=api -v $DIR/live:/app/data/live -v $DIR/artifacts:/app/artifacts "\$\$(cat $DIR/image)"'
ExecStop=/usr/bin/docker stop masteryloop

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl restart masteryloop

healthy() {
  for _ in $(seq 1 40); do
    if curl -sf --max-time 3 http://127.0.0.1/health >/dev/null; then return 0; fi
    sleep 3
  done
  return 1
}

if healthy; then
  echo "DEPLOYED $IMAGE"
  curl -s http://127.0.0.1/model-info | head -c 400; echo
  docker image prune -af --filter "until=72h" >/dev/null 2>&1 || true
  exit 0
fi

echo "UNHEALTHY: $IMAGE did not pass /health" >&2
if [ -s "$DIR/image.previous" ]; then
  prev="$(cat "$DIR/image.previous")"
  echo "ROLLING BACK to $prev" >&2
  echo "$prev" > "$DIR/image"
  systemctl restart masteryloop
  healthy && echo "ROLLED BACK to $prev" >&2
fi
exit 1
