#!/usr/bin/env bash
set -euo pipefail

echo "=== ShareLok GCP Always Free e2-micro Bootstrap ==="

# 1. Add 2 GB swapfile (essential on 1 GB e2-micro RAM for Docker + PyMuPDF builds)
if [ ! -f /swapfile ]; then
  echo "[1/4] Creating 2 GB swapfile..."
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
else
  echo "[1/4] Swapfile already exists."
fi

# 2. Install Docker + Compose plugin
if ! command -v docker >/dev/null 2>&1; then
  echo "[2/4] Installing Docker..."
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
else
  echo "[2/4] Docker already installed."
fi

# 3. Persistent SQLite data directory
echo "[3/4] Preparing persistent data directory /var/lib/freshgrad..."
# The app container runs as root, so the host dir can be root-only. It holds users' CVs.
sudo mkdir -p /var/lib/freshgrad
sudo chown root:root /var/lib/freshgrad
sudo chmod 700 /var/lib/freshgrad

# 4. Clone or update repo
REPO_DIR="$HOME/freshgrad-agent"
if [ ! -d "$REPO_DIR/.git" ]; then
  echo "[4/4] Cloning freshgrad-agent..."
  git clone https://github.com/gzviolet21/freshgrad-agent.git "$REPO_DIR"
else
  echo "[4/4] Updating existing freshgrad-agent repo..."
  git -C "$REPO_DIR" pull --ff-only origin main
fi

EXT_IP="$(curl -s -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip || echo 'YOUR_VM_IP')"
SSLIP_DOMAIN="${EXT_IP//./-}.sslip.io"

echo ""
echo "=== Bootstrap Complete! ==="
echo "Next steps:"
echo "  1. Create $REPO_DIR/.env (copy your variables from Railway):"
echo "       nano $REPO_DIR/.env && chmod 600 $REPO_DIR/.env"
echo "     Set PUBLIC_BASE_URL=https://${SSLIP_DOMAIN}"
echo ""
echo "  2. Launch ShareLok with automatic HTTPS:"
echo "       cd $REPO_DIR/deploy/gcp"
echo "       APP_DOMAIN=${SSLIP_DOMAIN} sudo -E docker compose up -d --build"
echo ""
echo "  3. Verify:"
echo "       curl https://${SSLIP_DOMAIN}/health"
echo ""
echo "  4. IMPORTANT: Pause/stop Railway once GCP is live (Telegram only allows 1 polling instance per bot token)."
