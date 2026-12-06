#!/usr/bin/env bash
set -euo pipefail

# One-time installer for ShareLok auto-deploy (every 2 min) + daily SQLite backup (7-day retention).
# Needs NO sudo — runs completely under your user account.

REPO_DIR="${SHARELOK_REPO_DIR:-$HOME/freshgrad-agent}"
DEPLOY_SCRIPT="$REPO_DIR/deploy/gcp/auto_deploy.sh"
BACKUP_DIR="$HOME/sharelok-backups"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
chmod +x "$DEPLOY_SCRIPT"
[ -f "$REPO_DIR/.env" ] && chmod 600 "$REPO_DIR/.env"

# Backups hold users' CVs: write them with owner-only permissions (umask 077), and copy
# them out with `docker cp` so the host data dir can stay root-only (chmod 700).
BACKUP_CMD="umask 077 && docker exec sharelok-app python -c \"import sqlite3; s=sqlite3.connect('/data/freshgrad.db'); d=sqlite3.connect('/data/backup.db'); s.backup(d); d.close(); s.close()\" && docker cp sharelok-app:/data/backup.db \"$BACKUP_DIR/freshgrad-\$(date -u +\%Y\%m\%d).db\" && chmod 600 \"$BACKUP_DIR\"/freshgrad-*.db && docker exec sharelok-app rm -f /data/backup.db && find \"$BACKUP_DIR\" -name 'freshgrad-*.db' -mtime +7 -delete"

if command -v crontab >/dev/null 2>&1; then
  EXISTING="$(crontab -l 2>/dev/null || true)"
  FILTERED="$(printf '%s\n' "$EXISTING" | grep -v 'sharelok-auto-deploy' | grep -v 'sharelok-daily-backup' || true)"
  {
    [ -n "$FILTERED" ] && printf '%s\n' "$FILTERED"
    echo "*/2 * * * * $DEPLOY_SCRIPT # sharelok-auto-deploy"
    echo "0 3 * * * $BACKUP_CMD >/dev/null 2>&1 # sharelok-daily-backup"
  } | crontab -
  echo "✅ Installed via crontab:"
  crontab -l | grep 'sharelok-'
else
  # Fallback for minimal Ubuntu images without cron: systemd user timer
  UNIT_DIR="$HOME/.config/systemd/user"
  mkdir -p "$UNIT_DIR"

  cat >"$UNIT_DIR/sharelok-deploy.service" <<EOF
[Unit]
Description=ShareLok git auto-deploy

[Service]
Type=oneshot
ExecStart=/bin/bash $DEPLOY_SCRIPT
EOF

  cat >"$UNIT_DIR/sharelok-deploy.timer" <<EOF
[Unit]
Description=Check ShareLok origin/main every 2 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=2min
Unit=sharelok-deploy.service

[Install]
WantedBy=timers.target
EOF

  systemctl --user daemon-reload
  systemctl --user enable --now sharelok-deploy.timer
  loginctl enable-linger "$USER" 2>/dev/null || true
  echo "✅ Installed via systemd user timer (sharelok-deploy.timer):"
  systemctl --user list-timers sharelok-deploy.timer --no-pager
fi

echo ""
echo "Running an initial check right now..."
"$DEPLOY_SCRIPT"
echo "Done! Future pushes to main will auto-deploy within ~2 minutes."
echo "View deploy history anytime with: tail -n 30 ~/sharelok-deploy.log"
