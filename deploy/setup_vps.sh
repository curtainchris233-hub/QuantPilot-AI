#!/usr/bin/env bash
# ==============================================================================
# QuantPilot AI v3.0 — Ubuntu 22.04 / 24.04 VPS Provisioning Script
# Configures: 2GB Swap, Docker Engine + Compose v2, UFW (22, 80, 443).
# Idempotent: safe to re-run on an already-provisioned host.
# ==============================================================================
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: Run this script as root (e.g. sudo bash deploy/setup_vps.sh)." >&2
  exit 1
fi

if [ -f /etc/os-release ]; then
  . /etc/os-release
  echo "Detected OS: ${NAME:-unknown} ${VERSION_ID:-unknown}"
  if [ "${ID:-}" != "ubuntu" ]; then
    echo "WARNING: Script targets Ubuntu 22.04/24.04; proceeding on ${ID:-unknown}."
  fi
fi

export DEBIAN_FRONTEND=noninteractive

echo "[1/5] Updating apt packages and installing base dependencies..."
apt-get update -y
apt-get install -y --no-install-recommends \
  ca-certificates \
  curl \
  gnupg \
  lsb-release \
  ufw \
  git \
  gzip

echo "[2/5] Configuring 2GB swap file (/swapfile) for 2C4G VPS stability..."
if ! swapon --show | grep -q "/swapfile"; then
  if [ ! -f /swapfile ]; then
    fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=progress
    chmod 600 /swapfile
    mkswap /swapfile
  else
    chmod 600 /swapfile
  fi
  swapon /swapfile
fi

if ! grep -q "^/swapfile " /etc/fstab; then
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

cat <<'EOF' > /etc/sysctl.d/99-quantpilot.conf
vm.swappiness=10
vm.vfs_cache_pressure=50
EOF
sysctl --system >/dev/null

echo "[3/5] Installing Docker Engine & Docker Compose plugin..."
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc

  CODENAME="$(. /etc/os-release && echo "${VERSION_CODENAME}")"
  ARCH="$(dpkg --print-architecture)"
  echo "deb [arch=${ARCH} signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list

  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

systemctl enable docker
systemctl start docker

if [ -n "${SUDO_USER:-}" ] && id "${SUDO_USER}" >/dev/null 2>&1; then
  usermod -aG docker "${SUDO_USER}"
  echo "Added ${SUDO_USER} to docker group."
fi

echo "[4/5] Configuring UFW firewall (allow 22, 80, 443)..."
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp comment 'SSH'
ufw allow 80/tcp comment 'HTTP'
ufw allow 443/tcp comment 'HTTPS'
ufw allow 443/udp comment 'HTTP/3 QUIC'
ufw --force enable
ufw status verbose

echo "[5/5] Verifying Docker & Swap..."
docker --version
docker compose version
free -h

echo "=================================================================="
echo "VPS provisioning complete!"
echo "Next steps:"
echo "  1. cp .env.example .env && chmod 600 .env"
echo "  2. Set DOMAIN, POSTGRES_PASSWORD, BETTER_AUTH_SECRET, BETTER_AUTH_URL,"
echo "     ADMIN_EMAIL, INTERNAL_SERVICE_SECRET, and CORS_ORIGINS in .env"
echo "  3. docker compose -f docker-compose.prod.yml up -d --build"
echo "=================================================================="
