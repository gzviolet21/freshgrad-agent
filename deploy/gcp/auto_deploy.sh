#!/usr/bin/env bash
set -euo pipefail

# ShareLok auto-deploy poller for GCP e2-micro.
# Checks origin/main every 2 minutes; rebuilds & restarts only when a new commit lands.

REPO_DIR="${SHARELOK_REPO_DIR:-$HOME/freshgrad-agent}"
LOG_FILE="${SHARELOK_DEPLOY_LOG:-$HOME/sharelok-deploy.log}"
LOCK_FILE="/tmp/sharelok-auto-deploy.lock"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  exit 0
fi

cd "$REPO_DIR"
git fetch -q origin main

LOCAL_SHA="$(git rev-parse HEAD)"
REMOTE_SHA="$(git rev-parse origin/main)"

if [ "$LOCAL_SHA" = "$REMOTE_SHA" ]; then
  exit 0
fi

# Derive APP_DOMAIN from PUBLIC_BASE_URL in .env (strips scheme, quotes, trailing slash)
APP_DOMAIN=""
if [ -f "$REPO_DIR/.env" ]; then
  APP_DOMAIN="$(grep '^PUBLIC_BASE_URL=' "$REPO_DIR/.env" | tail -n 1 | cut -d= -f2- | tr -d '\"'\''' | sed -E 's#^https?://##; s#/.*$##')"
fi
if [ -z "$APP_DOMAIN" ]; then
  EXT_IP="$(curl -s -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip || true)"
  if [ -n "$EXT_IP" ]; then
    APP_DOMAIN="${EXT_IP//./-}.sslip.io"
  fi
fi

{
  echo "[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] New commit detected: ${LOCAL_SHA:0:7} -> ${REMOTE_SHA:0:7} (APP_DOMAIN=${APP_DOMAIN})"
  git pull --ff-only origin main
  cd "$REPO_DIR/deploy/gcp"
  APP_DOMAIN="$APP_DOMAIN" docker compose up -d --build
  docker image prune -f >/dev/null 2>&1 || true
  echo "[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] Deploy finished cleanly."
} >>"$LOG_FILE" 2>&1
