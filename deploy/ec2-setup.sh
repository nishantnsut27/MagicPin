#!/usr/bin/env bash
set -euo pipefail

# AWS EC2 (Ubuntu 24.04) one-command setup for Vera Engagement Engine.
# Runs ONE Docker container (stateful in-memory) bound to 127.0.0.1:8000.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "==> Checking .env file..."
if [[ ! -f .env ]]; then
  echo "ERROR: .env not found in $REPO_DIR"
  echo "Copy .env.example to .env and fill in your secrets first."
  exit 1
fi

for key in GROQ_API_KEY GROQ_API_KEY_2 OPENROUTER_API_KEY; do
  if ! grep -Eq "^${key}=.+" .env; then
    echo "WARNING: ${key} appears empty or missing in .env"
  fi
done

echo "==> Installing Docker (if missing)..."
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl gnupg
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi

echo "==> Building and starting single Vera container..."
sudo docker compose up -d --build --remove-orphans

echo "==> Waiting for /v1/healthz..."
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/v1/healthz >/dev/null 2>&1; then
    echo "Health check OK:"
    curl -fsS http://127.0.0.1:8000/v1/healthz
    echo ""
    echo "Metadata:"
    curl -fsS http://127.0.0.1:8000/v1/metadata
    echo ""
    break
  fi
  sleep 1
done

if ! curl -fsS http://127.0.0.1:8000/v1/healthz >/dev/null 2>&1; then
  echo "ERROR: Vera failed health check. Recent logs:"
  sudo docker compose logs --tail=50 vera
  exit 1
fi

echo ""
echo "==> Done! Local service is live on http://127.0.0.1:8000"
echo "    Next step: expose HTTPS using Caddy (with a domain) or cloudflared (no domain)."
