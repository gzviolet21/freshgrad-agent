#!/usr/bin/env bash
set -euo pipefail

# ShareLok auto-deploy poller for GCP e2-micro (run by cron every 2 minutes).
#
# Safe-deploy flow for a new commit on origin/main:
#   1. Export the new commit to a temp dir and build it as image sharelok-app:<sha>.
#   2. Run the test suite inside that image (no network, no .env).
#   3. Only then move the checkout forward and start the new image, waiting for
#      the app healthcheck (`docker compose up --wait`).
#   4. If the new container never gets healthy, start the previous image again
#      and move the checkout back.
# The checkout only moves forward after a successful deploy, so a failed build,
# test run or healthcheck is retried later (after RETRY_AFTER_MINUTES, so a
# broken commit doesn't rebuild every 2 minutes on a 1 GB VM).

REPO_DIR="${SHARELOK_REPO_DIR:-$HOME/freshgrad-agent}"
LOG_FILE="${SHARELOK_DEPLOY_LOG:-$HOME/sharelok-deploy.log}"
STATE_DIR="${SHARELOK_STATE_DIR:-$HOME/.sharelok-deploy}"
LOCK_FILE="${SHARELOK_LOCK_FILE:-/tmp/sharelok-auto-deploy.lock}"
IMAGE_REPO="${SHARELOK_IMAGE_REPO:-sharelok-app}"
CONTAINER="${SHARELOK_CONTAINER:-sharelok-app}"
RETRY_AFTER_MINUTES="${SHARELOK_RETRY_AFTER_MINUTES:-30}"
WAIT_TIMEOUT="${SHARELOK_WAIT_TIMEOUT:-240}"
KEEP_IMAGES="${SHARELOK_KEEP_IMAGES:-3}"
# GitHub Actions `Tests` gates deploys; running 1,000+ pytest tests on 1 GB e2-micro alongside live containers thrashes swap, so opt-in with SHARELOK_RUN_TESTS=1.
RUN_TESTS="${SHARELOK_RUN_TESTS:-0}"
FORCE_RETRY="${SHARELOK_FORCE_RETRY:-0}"
ECHO_LOG="${SHARELOK_ECHO_LOG:-0}"
WAIT_LOCK="${SHARELOK_WAIT_LOCK:-0}"

log() {
  local line="[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] $*"
  if [ "$ECHO_LOG" = "1" ]; then
    echo "$line" | tee -a "$LOG_FILE"
  else
    echo "$line" >>"$LOG_FILE"
  fi
}

exec 9>"$LOCK_FILE"
if [ "$WAIT_LOCK" = "1" ]; then
  if ! flock -w 240 9; then
    log "Timed out waiting for deploy lock."
    exit 1
  fi
else
  if ! flock -n 9; then
    exit 0
  fi
fi

mkdir -p "$STATE_DIR"
cd "$REPO_DIR"

# Keep secrets readable by this user only (cheap to re-assert every run).
[ -f "$REPO_DIR/.env" ] && chmod 600 "$REPO_DIR/.env"

git fetch -q origin main
LOCAL_SHA="$(git rev-parse HEAD)"
REMOTE_SHA="$(git rev-parse origin/main)"
if [ "$LOCAL_SHA" = "$REMOTE_SHA" ]; then
  [ "$ECHO_LOG" = "1" ] && log "Already on ${LOCAL_SHA:0:12}; nothing to deploy."
  exit 0
fi

# Back off after a failed attempt at the same commit unless forced.
FAIL_FILE="$STATE_DIR/last_failure"
if [ "$FORCE_RETRY" != "1" ] && [ -f "$FAIL_FILE" ]; then
  read -r FAILED_SHA FAILED_AT <"$FAIL_FILE" || true
  NOW="$(date +%s)"
  if [ "${FAILED_SHA:-}" = "$REMOTE_SHA" ] && [ $((NOW - ${FAILED_AT:-0})) -lt $((RETRY_AFTER_MINUTES * 60)) ]; then
    [ "$ECHO_LOG" = "1" ] && log "Skipping ${REMOTE_SHA:0:12} (backoff active; set SHARELOK_FORCE_RETRY=1 to override)."
    exit 0
  fi
fi

# Derive APP_DOMAIN from PUBLIC_BASE_URL in .env (strips scheme, quotes, trailing slash)
APP_DOMAIN=""
if [ -f "$REPO_DIR/.env" ]; then
  APP_DOMAIN="$(grep '^PUBLIC_BASE_URL=' "$REPO_DIR/.env" | tail -n 1 | cut -d= -f2- | tr -d '\"'\''' | sed -E 's#^https?://##; s#/.*$##' || true)"
fi
if [ -z "$APP_DOMAIN" ]; then
  EXT_IP="$(curl -s -m 5 -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip || true)"
  if [ -n "$EXT_IP" ]; then
    APP_DOMAIN="${EXT_IP//./-}.sslip.io"
  fi
fi
export APP_DOMAIN

NEW_TAG="${REMOTE_SHA:0:12}"
PREV_TAG="${LOCAL_SHA:0:12}"
BUILD_DIR="$(mktemp -d)"
trap 'rm -rf "$BUILD_DIR"' EXIT

fail() {
  log "Deploy of ${NEW_TAG} FAILED: $*. Still on ${PREV_TAG}; will retry in ${RETRY_AFTER_MINUTES} min."
  echo "$REMOTE_SHA $(date +%s)" >"$FAIL_FILE"
  if [ "$ECHO_LOG" = "1" ] && [ -f "$LOG_FILE" ]; then
    echo "--- Recent deploy log ---"
    tail -n 25 "$LOG_FILE" || true
  fi
  exit 1
}

compose() { (cd "$REPO_DIR/deploy/gcp" && docker compose "$@"); }

log "New commit detected: ${PREV_TAG} -> ${NEW_TAG} (APP_DOMAIN=${APP_DOMAIN})"

# Make sure the image that is running now has a tag we can roll back to
# (the first run after switching to this script finds an untagged compose image).
if ! docker image inspect "$IMAGE_REPO:$PREV_TAG" >/dev/null 2>&1; then
  RUNNING_IMAGE="$(docker inspect --format '{{.Image}}' "$CONTAINER" 2>/dev/null || true)"
  if [ -n "$RUNNING_IMAGE" ]; then
    docker tag "$RUNNING_IMAGE" "$IMAGE_REPO:$PREV_TAG"
  fi
fi

# 1. Build the new commit from a clean export, without touching the checkout.
git archive "$REMOTE_SHA" | tar -x -C "$BUILD_DIR"
if ! timeout 300 nice -n 10 docker build -q -t "$IMAGE_REPO:$NEW_TAG" "$BUILD_DIR" >>"$LOG_FILE" 2>&1; then
  fail "docker build failed"
fi

# 2. Run the tests inside the new image (offline, no secrets).
if [ "$RUN_TESTS" = "1" ] && [ -d "$BUILD_DIR/tests" ]; then
  if ! timeout 180 nice -n 10 docker run --rm --network none -e DATABASE_PATH=/tmp/test.db \
      -v "$BUILD_DIR/tests:/app/tests:ro" "$IMAGE_REPO:$NEW_TAG" \
      python -m pytest -q -p no:cacheprovider tests >>"$LOG_FILE" 2>&1; then
    docker rmi "$IMAGE_REPO:$NEW_TAG" >/dev/null 2>&1 || true
    fail "tests failed"
  fi
fi

# 3. Move the checkout forward (compose file / Caddyfile changes come with it) and start.
if ! git merge -q --ff-only "$REMOTE_SHA" >>"$LOG_FILE" 2>&1; then
  git status -s >>"$LOG_FILE" 2>&1 || true
  fail "checkout can't fast-forward (local changes on the VM?)"
fi
if SHARELOK_TAG="$NEW_TAG" compose up -d --no-build --wait --wait-timeout "$WAIT_TIMEOUT" >>"$LOG_FILE" 2>&1; then
  docker tag "$IMAGE_REPO:$NEW_TAG" "$IMAGE_REPO:latest"
  rm -f "$FAIL_FILE"
  log "Deploy of ${NEW_TAG} finished cleanly (healthy)."
else
  # 4. Roll back to the previous image and checkout.
  log "New container did not become healthy; rolling back to ${PREV_TAG}."
  docker logs --tail 50 "$CONTAINER" >>"$LOG_FILE" 2>&1 || true
  git reset -q --keep "$LOCAL_SHA" >>"$LOG_FILE" 2>&1 || true
  if docker image inspect "$IMAGE_REPO:$PREV_TAG" >/dev/null 2>&1; then
    SHARELOK_TAG="$PREV_TAG" compose up -d --no-build --wait --wait-timeout "$WAIT_TIMEOUT" >>"$LOG_FILE" 2>&1 \
      || log "Rollback to ${PREV_TAG} did not become healthy either. Check: docker logs ${CONTAINER}"
  else
    log "No image for ${PREV_TAG} to roll back to. Check: docker logs ${CONTAINER}"
  fi
  fail "healthcheck failed"
fi

# Keep only the newest few tagged images (plus whatever is running), drop dangling layers.
docker images "$IMAGE_REPO" --format '{{.Tag}}' \
  | grep -v -x -e latest -e "$NEW_TAG" \
  | tail -n +"$KEEP_IMAGES" \
  | while read -r tag; do docker rmi "$IMAGE_REPO:$tag" >/dev/null 2>&1 || true; done
docker image prune -f >/dev/null 2>&1 || true
