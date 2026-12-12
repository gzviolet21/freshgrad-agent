#!/usr/bin/env bash
set -euo pipefail

# ShareLok auto-deploy poller for GCP e2-micro (run by cron every 2 minutes).
#
# Safe-deploy flow for a new commit on origin/main:
#   0. Wait until GitHub CI ("Tests" workflow check runs) is green for that exact
#      commit. Pending, failed or unknown (API unreachable) -> don't deploy yet.
#   1. Export the new commit to a temp dir and build it as image sharelok-app:<sha>.
#   2. Optionally (SHARELOK_RUN_TESTS=1) run the tests inside that image too.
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
# A cold `pip install` of requirements.lock takes over 5 min on the e2-micro.
BUILD_TIMEOUT="${SHARELOK_BUILD_TIMEOUT:-900}"
# GitHub CI is the test gate (REQUIRE_CI below). Running 1,000+ pytest tests on the
# 1 GB e2-micro next to live containers takes 4+ min and thrashes swap, so in-VM
# tests are opt-in with SHARELOK_RUN_TESTS=1.
RUN_TESTS="${SHARELOK_RUN_TESTS:-0}"
# Only deploy commits whose required GitHub check runs all concluded "success".
# Fails closed: if the API can't be reached, nothing deploys until it can.
REQUIRE_CI="${SHARELOK_REQUIRE_CI:-1}"
# Check-run names (job names in .github/workflows/tests.yml), separated by "|".
REQUIRED_CHECKS="${SHARELOK_REQUIRED_CHECKS:-pytest (Python 3.12)|Frontend & Baileys JS syntax check}"
# Optional token (only needed if the repo goes private or the 60 req/h anonymous limit bites).
GITHUB_TOKEN="${SHARELOK_GITHUB_TOKEN:-}"
FORCE_RETRY="${SHARELOK_FORCE_RETRY:-0}"
ECHO_LOG="${SHARELOK_ECHO_LOG:-0}"
WAIT_LOCK="${SHARELOK_WAIT_LOCK:-0}"
LOCK_WAIT_SECONDS="${SHARELOK_LOCK_WAIT_SECONDS:-240}"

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
  if ! flock -w "$LOCK_WAIT_SECONDS" 9; then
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

# Only deploy what GitHub CI has passed (cron would otherwise ship a commit
# seconds after the push, before or despite a red Tests run).
github_repo_slug() {
  git config --get remote.origin.url | sed -E 's#^(https://github\.com/|git@github\.com:)##; s#\.git$##'
}

# Prints "success", "pending" or "failure: <check> <conclusion>".
ci_status() {
  local sha="$1" slug name body conclusion status
  slug="$(github_repo_slug)"
  local -a auth=()
  [ -n "$GITHUB_TOKEN" ] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
  IFS='|' read -r -a names <<<"$REQUIRED_CHECKS"
  for name in "${names[@]}"; do
    if ! body="$(curl -fsS -m 15 -G "${auth[@]}" \
        -H 'Accept: application/vnd.github+json' \
        --data-urlencode "check_name=$name" --data-urlencode 'filter=latest' \
        "https://api.github.com/repos/$slug/commits/$sha/check-runs" 2>/dev/null)"; then
      echo "pending (GitHub API unreachable)"
      return
    fi
    status="$(printf '%s' "$body" | grep -o '"status": *"[a-z_]*"' | head -n 1 | sed -E 's/.*"([a-z_]*)"$/\1/' || true)"
    conclusion="$(printf '%s' "$body" | grep -o '"conclusion": *"[a-z_]*"' | head -n 1 | sed -E 's/.*"([a-z_]*)"$/\1/' || true)"
    if [ "$status" != "completed" ]; then
      echo "pending ($name: ${status:-not started})"
      return
    fi
    if [ "$conclusion" != "success" ]; then
      echo "failure: $name $conclusion"
      return
    fi
  done
  echo "success"
}

if [ "$REQUIRE_CI" = "1" ]; then
  CI_STATE="$(ci_status "$REMOTE_SHA")"
  if [ "$CI_STATE" != "success" ]; then
    # Log a blocked commit once (not every 2 min), or always when run by hand / Actions.
    CI_NOTE_FILE="$STATE_DIR/ci_blocked"
    if [ "$ECHO_LOG" = "1" ] || [ "$(cat "$CI_NOTE_FILE" 2>/dev/null)" != "$REMOTE_SHA $CI_STATE" ]; then
      log "Not deploying ${REMOTE_SHA:0:12}: CI is $CI_STATE. Still on ${LOCAL_SHA:0:12}."
      echo "$REMOTE_SHA $CI_STATE" >"$CI_NOTE_FILE"
    fi
    # A red commit is a hard failure for the Actions/manual path; pending is just "later".
    case "$CI_STATE" in failure*) exit 1 ;; *) exit 0 ;; esac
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
if ! timeout "$BUILD_TIMEOUT" nice -n 10 docker build -q -t "$IMAGE_REPO:$NEW_TAG" "$BUILD_DIR" >>"$LOG_FILE" 2>&1; then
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
  if ! git diff --quiet "$LOCAL_SHA" "$REMOTE_SHA" -- deploy/gcp/Caddyfile 2>/dev/null; then
    docker exec sharelok-caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >>"$LOG_FILE" 2>&1 \
      || log "Warning: failed to reload Caddyfile; restart caddy container if needed."
  fi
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
  | { grep -v -x -e latest -e "$NEW_TAG" || true; } \
  | tail -n +"$KEEP_IMAGES" \
  | while read -r tag; do docker rmi "$IMAGE_REPO:$tag" >/dev/null 2>&1 || true; done
docker image prune -f >/dev/null 2>&1 || true
