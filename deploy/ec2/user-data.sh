#!/bin/bash
# MasteryLoop on a single EC2 instance (the small, presentation-sized deployment).
#
# Paste this whole file into EC2 > Launch instance > Advanced details > User data.
# Before pasting, change the two values below. Then open http://<instance public IP>/
#
#   Image:  Amazon Linux 2023, 64-bit (Arm)     Type: t4g.small (2 vCPU, 2 GB)
#   Firewall: allow HTTP (port 80) from anywhere. No SSH, no key pair, no IAM role needed.
#
# Students, papers and results are kept on the instance disk, so they survive restarts.
# To update the app after pushing a new image: EC2 console > Instance state > Reboot.
# After the presentation: EC2 console > Instance state > Terminate (deletes everything).
set -euo pipefail

IMAGE="DOCKERHUB_USER/masteryloop-api:latest"       # <-- the image on Docker Hub
DASHBOARD_PASSWORD="CHANGE_THIS_PASSWORD"            # <-- dashboard sign-in password (user: teacher)

dnf install -y docker
systemctl enable --now docker

mkdir -p /opt/masteryloop/live /opt/masteryloop/artifacts
chown -R 1001:1001 /opt/masteryloop/live /opt/masteryloop/artifacts   # the container runs as uid 1001

# Settings for the container; readable by root only.
umask 077
cat > /opt/masteryloop/env <<EOF
MASTERYLOOP_USER=teacher
MASTERYLOOP_PASSWORD=${DASHBOARD_PASSWORD}
MASTERYLOOP_SECRET_KEY=$(openssl rand -hex 32)
MASTERYLOOP_API_KEY=$(openssl rand -hex 24)
GUNICORN_CMD_ARGS=--workers 2 --timeout 60
EOF
umask 022

# A service that pulls the newest image every time it starts (so a reboot updates the app).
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
ExecStartPre=-/usr/bin/docker pull ${IMAGE}
ExecStart=/usr/bin/docker run --name masteryloop -p 80:5000 --env-file /opt/masteryloop/env \
  -v /opt/masteryloop/live:/app/data/live -v /opt/masteryloop/artifacts:/app/artifacts ${IMAGE}
ExecStop=/usr/bin/docker stop masteryloop

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now masteryloop.service
