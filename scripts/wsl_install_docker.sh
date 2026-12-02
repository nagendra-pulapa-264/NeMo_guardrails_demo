#!/usr/bin/env bash
# One-time Docker Engine install inside WSL2 Ubuntu (official Docker apt repo).
# Run from Windows PowerShell:
#   wsl -d Ubuntu -- sudo bash "/mnt/c/Users/nagpu/OneDrive/Desktop/Guardrails_prototype/scripts/wsl_install_docker.sh"
set -euo pipefail

TARGET_USER="${SUDO_USER:-$(whoami)}"

apt-get update
apt-get install -y ca-certificates curl
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin

systemctl enable --now docker
# Let the normal user run docker without sudo (so the prototype scripts can manage the container).
usermod -aG docker "$TARGET_USER"

echo
echo "Docker installed: $(docker --version)"
echo "User '$TARGET_USER' added to the 'docker' group."
