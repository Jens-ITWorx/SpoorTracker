#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REQUESTED_APP_DIR="${SPOORTRACK_DIR:-$SCRIPT_DIR/..}"
if ! APP_DIR="$(cd -- "$REQUESTED_APP_DIR" 2>/dev/null && pwd -P)"; then
  echo "SpoorTracker directory does not exist: $REQUESTED_APP_DIR" >&2
  exit 2
fi

for marker in \
  Dockerfile.unraid \
  package.json \
  scripts/unraid_redeploy.sh \
  spoortracker-backend/app/main.py \
  unraid/spoortracker-template.xml; do
  if [ ! -f "$APP_DIR/$marker" ]; then
    echo "Refusing redeploy: $APP_DIR is not a recognizable SpoorTracker checkout (missing $marker)." >&2
    exit 2
  fi
done

cd "$APP_DIR"

if [ -f "$APP_DIR/.env" ]; then
  set -a
  # Accept a dotenv file prepared on Windows without retaining carriage returns.
  # shellcheck disable=SC1090
  . <(sed 's/\r$//' "$APP_DIR/.env")
  set +a
fi

# Values from the local .env must participate in deployment configuration.
GIT_REMOTE="${SPOORTRACK_GIT_REMOTE:-}"
BRANCH="${SPOORTRACK_BRANCH:-main}"
INSTALL_UNRAID_TEMPLATE="${SPOORTRACK_INSTALL_UNRAID_TEMPLATE:-true}"
UNRAID_TEMPLATE_DIR="${SPOORTRACK_UNRAID_TEMPLATE_DIR:-/boot/config/plugins/dockerMan/templates-user}"
UNRAID_TEMPLATE_PATH="${SPOORTRACK_UNRAID_TEMPLATE_PATH:-$UNRAID_TEMPLATE_DIR/my-spoortracker.xml}"
UNRAID_LEGACY_TEMPLATE_PATH="$UNRAID_TEMPLATE_DIR/my-SpoorTracker.xml"
UNRAID_IMAGE_DIR="${SPOORTRACK_UNRAID_IMAGE_DIR:-/boot/config/plugins/dockerMan/images}"
UNRAID_ICON_PATH="${SPOORTRACK_UNRAID_ICON_PATH:-$UNRAID_IMAGE_DIR/spoortracker-icon.png}"
HOST_WEB_PORT="${SPOORTRACK_WEB_PORT:-1201}"
DATA_DIR_INPUT="${SPOORTRACK_DATA_DIR_HOST:-$APP_DIR/data}"
LEGACY_DATA_VOLUME="${SPOORTRACK_LEGACY_DATA_VOLUME:-spoortrack_spoortracker-data}"
IMAGE="${SPOORTRACK_IMAGE:-spoortracker:${GITEA_COMMIT_SHA:-unraid}}"
CONTAINER_NAME="${SPOORTRACK_CONTAINER_NAME:-spoortracker}"
ALLOW_LEGACY_CONTAINER_REPLACEMENT="${SPOORTRACK_ALLOW_LEGACY_CONTAINER_REPLACEMENT:-false}"
HEALTH_TIMEOUT_SECONDS="${SPOORTRACK_HEALTH_TIMEOUT_SECONDS:-180}"
RUNTIME_UID="${SPOORTRACK_RUNTIME_UID:-10001}"
RUNTIME_GID="${SPOORTRACK_RUNTIME_GID:-10001}"

case "$DATA_DIR_INPUT" in
  /*) DATA_DIR_CANDIDATE="$DATA_DIR_INPUT" ;;
  *) DATA_DIR_CANDIDATE="$APP_DIR/$DATA_DIR_INPUT" ;;
esac
if ! DATA_DIR="$(python3 - "$DATA_DIR_CANDIDATE" "$APP_DIR" <<'PY'
import os
import re
import sys
from pathlib import Path

raw = Path(os.path.abspath(sys.argv[1]))
app_dir = Path(sys.argv[2]).resolve(strict=True)

# resolve() would hide symlink traversal. Inspect every existing lexical
# component first, including a broken terminal symlink.
component = raw
while True:
    if component.is_symlink():
        raise SystemExit(f"Refusing symlinked SPOORTRACK_DATA_DIR_HOST component: {component}")
    parent = component.parent
    if parent == component:
        break
    component = parent

resolved = raw.resolve(strict=False)
allowed = resolved == app_dir / "data"
if not allowed:
    for appdata_root in (Path("/mnt/user/appdata"), Path("/mnt/cache/appdata")):
        try:
            relative = resolved.relative_to(appdata_root)
        except ValueError:
            continue
        allowed = (
            len(relative.parts) == 2
            and re.fullmatch(r"spoortrack(?:er)?(?:[-_.][a-z0-9]+)*", relative.parts[0], re.IGNORECASE)
            is not None
            and relative.parts[1] == "data"
        )
        if allowed:
            break

if not allowed:
    raise SystemExit(
        "Refusing broad SPOORTRACK_DATA_DIR_HOST; use <checkout>/data or "
        "/mnt/{user,cache}/appdata/spoortracker[-suffix]/data"
    )

print(resolved)
PY
)"; then
  exit 2
fi

if ! [[ "$HOST_WEB_PORT" =~ ^[0-9]+$ ]] || [ "$HOST_WEB_PORT" -lt 1 ] || [ "$HOST_WEB_PORT" -gt 65535 ]; then
  echo "SPOORTRACK_WEB_PORT must be an integer between 1 and 65535." >&2
  exit 2
fi
if ! [[ "$CONTAINER_NAME" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]]; then
  echo "SPOORTRACK_CONTAINER_NAME contains unsupported characters." >&2
  exit 2
fi
IMAGE_LEAF="${IMAGE##*/}"
IMAGE_REPOSITORY="${IMAGE_LEAF%%[:@]*}"
case "$IMAGE_REPOSITORY" in
  spoortracker|spoortracker-*|spoortracker_*|spoortracker.*) ;;
  *)
    echo "SPOORTRACK_IMAGE must use a SpoorTracker-specific repository name." >&2
    exit 2
    ;;
esac
if ! [[ "$HEALTH_TIMEOUT_SECONDS" =~ ^[0-9]+$ ]] || [ "$HEALTH_TIMEOUT_SECONDS" -lt 30 ] || [ "$HEALTH_TIMEOUT_SECONDS" -gt 600 ]; then
  echo "SPOORTRACK_HEALTH_TIMEOUT_SECONDS must be an integer between 30 and 600." >&2
  exit 2
fi
if ! [[ "$RUNTIME_UID" =~ ^[0-9]+$ ]] || [ "$RUNTIME_UID" -lt 1 ] || [ "$RUNTIME_UID" -gt 2147483647 ]; then
  echo "SPOORTRACK_RUNTIME_UID must be an integer between 1 and 2147483647." >&2
  exit 2
fi
if ! [[ "$RUNTIME_GID" =~ ^[0-9]+$ ]] || [ "$RUNTIME_GID" -lt 1 ] || [ "$RUNTIME_GID" -gt 2147483647 ]; then
  echo "SPOORTRACK_RUNTIME_GID must be an integer between 1 and 2147483647." >&2
  exit 2
fi
case "$DATA_DIR" in
  /|"$APP_DIR"|"$APP_DIR/.git"|"$APP_DIR/.git/"*)
    echo "Refusing unsafe SPOORTRACK_DATA_DIR_HOST: $DATA_DIR" >&2
    exit 2
    ;;
esac

: "${ADMIN_USERNAME:?Set ADMIN_USERNAME in $APP_DIR/.env}"
: "${ADMIN_PASSWORD:?Set ADMIN_PASSWORD in $APP_DIR/.env}"
: "${WEBHOOK_SECRET:?Set WEBHOOK_SECRET in $APP_DIR/.env}"
: "${AI_ANALYSIS_SECRET:?Set AI_ANALYSIS_SECRET in $APP_DIR/.env}"

if [ "${SPOORTRACK_VALIDATE_CONFIG_ONLY:-false}" = "true" ]; then
  printf 'APP_DIR=%s\nWEB_PORT=%s\nDATA_DIR=%s\nIMAGE=%s\nCONTAINER_NAME=%s\nBRANCH=%s\n' \
    "$APP_DIR" "$HOST_WEB_PORT" "$DATA_DIR" "$IMAGE" "$CONTAINER_NAME" "$BRANCH"
  exit 0
fi

set_template_config_value() {
  local target="$1"
  SPOORTRACK_TEMPLATE_VALUE="${2:-}" \
    python3 "$SCRIPT_DIR/update_unraid_template.py" "$UNRAID_TEMPLATE_PATH" "$target"
}

set_template_config_default_value() {
  local target="$1"
  SPOORTRACK_TEMPLATE_VALUE="${2:-}" \
    python3 "$SCRIPT_DIR/update_unraid_template.py" "$UNRAID_TEMPLATE_PATH" --config-default "$target"
}

set_template_element_value() {
  local tag="$1"
  SPOORTRACK_TEMPLATE_VALUE="${2:-}" \
    python3 "$SCRIPT_DIR/update_unraid_template.py" "$UNRAID_TEMPLATE_PATH" --element "$tag"
}

if [ -n "${GITEA_COMMIT_SHA:-}" ]; then
  echo "Using controller-prepared source revision ${GITEA_COMMIT_SHA}; skipping branch fetch."
else
  git_repo() {
    git -c "safe.directory=$APP_DIR" -C "$APP_DIR" "$@"
  }

  if [ ! -d "$APP_DIR/.git" ]; then
    echo "Refusing redeploy: $APP_DIR is not an existing Git checkout." >&2
    exit 2
  fi
  GIT_TOP="$(git_repo rev-parse --show-toplevel)"
  GIT_TOP="$(cd -- "$GIT_TOP" && pwd -P)"
  if [ "$GIT_TOP" != "$APP_DIR" ]; then
    echo "Refusing redeploy: resolved Git root $GIT_TOP does not equal $APP_DIR." >&2
    exit 2
  fi
  if [ -n "$(git_repo status --porcelain --untracked-files=all)" ]; then
    echo "Refusing redeploy: working-tree changes or untracked source files would make the image differ from the reviewed revision." >&2
    exit 2
  fi

  if ! git_repo remote get-url origin >/dev/null 2>&1; then
    if [ -z "$GIT_REMOTE" ]; then
      echo "No origin remote configured. Set SPOORTRACK_GIT_REMOTE explicitly." >&2
      exit 1
    fi
    git_repo remote add origin "$GIT_REMOTE"
  elif [ -n "$GIT_REMOTE" ]; then
    git_repo remote set-url origin "$GIT_REMOTE"
  fi

  git_repo fetch origin "$BRANCH"
  git_repo reset --hard "origin/$BRANCH"
fi

if [ "$INSTALL_UNRAID_TEMPLATE" = "true" ] && [ -f "$APP_DIR/unraid/spoortracker-template.xml" ]; then
  mkdir -p "$(dirname "$UNRAID_TEMPLATE_PATH")"
  rm -f "$UNRAID_LEGACY_TEMPLATE_PATH"
  cp "$APP_DIR/unraid/spoortracker-template.xml" "$UNRAID_TEMPLATE_PATH"
  TEMPLATE_WEB_UI="http://[IP]:[PORT:$HOST_WEB_PORT]/"
  TEMPLATE_EXTRA_PARAMS="--label org.spoortracker.application=spoortracker --label net.unraid.docker.managed=dockerman --label net.unraid.docker.icon=$UNRAID_ICON_PATH --label net.unraid.docker.webui=$TEMPLATE_WEB_UI"
  set_template_element_value "Name" "$CONTAINER_NAME"
  set_template_element_value "Repository" "$IMAGE"
  set_template_element_value "WebUI" "$TEMPLATE_WEB_UI"
  set_template_element_value "TemplateURL" "$UNRAID_TEMPLATE_PATH"
  set_template_element_value "Icon" "$UNRAID_ICON_PATH"
  set_template_element_value "ExtraParams" "$TEMPLATE_EXTRA_PARAMS"
  set_template_config_default_value "8080" "$HOST_WEB_PORT"
  set_template_config_default_value "/data" "$DATA_DIR"
  set_template_config_value "ADMIN_USERNAME" "${ADMIN_USERNAME:-admin}"
  set_template_config_value "ADMIN_PASSWORD" "$ADMIN_PASSWORD"
  set_template_config_value "WEBHOOK_SECRET" "$WEBHOOK_SECRET"
  set_template_config_value "AI_ANALYSIS_SECRET" "$AI_ANALYSIS_SECRET"
  set_template_config_value "AI_PROVIDER" "${AI_PROVIDER:-ollama}"
  set_template_config_value "OLLAMA_BASE_URL" "${OLLAMA_BASE_URL:-}"
  set_template_config_value "OLLAMA_MODEL" "${OLLAMA_MODEL:-qwen3.5:4b}"
  set_template_config_value "POLL_INTERVAL" "${POLL_INTERVAL:-60}"
  set_template_config_value "ENABLE_RATE_LIMIT" "${ENABLE_RATE_LIMIT:-true}"
  set_template_config_value "SECURE_COOKIES" "${SECURE_COOKIES:-false}"
  set_template_config_value "CORS_ORIGINS" "${CORS_ORIGINS:-http://localhost:$HOST_WEB_PORT,http://127.0.0.1:$HOST_WEB_PORT}"
  chmod 600 "$UNRAID_TEMPLATE_PATH"
  echo "Installed Unraid DockerMan template: $UNRAID_TEMPLATE_PATH"
fi

if [ "$INSTALL_UNRAID_TEMPLATE" = "true" ] && [ -f "$APP_DIR/public/icon-512.png" ]; then
  mkdir -p "$(dirname "$UNRAID_ICON_PATH")"
  cp "$APP_DIR/public/icon-512.png" "$UNRAID_ICON_PATH"
  echo "Installed Unraid DockerMan icon: $UNRAID_ICON_PATH"
fi

# Validate the data tree before stopping containers, reading a legacy volume or
# opening auth.db as root. This closes symlink/special-file write-through paths
# as well as keeping a rejected deployment side-effect free for live services.
if [ "$(id -u)" -ne 0 ]; then
  echo "Unraid redeploy must run as root to prepare the bind-mounted data directory for the non-root container." >&2
  exit 2
fi
mkdir -p "$DATA_DIR"
validate_data_tree() {
  python3 - "$DATA_DIR" <<'PY'
import os
import stat
import sys
from pathlib import Path

data_dir = Path(sys.argv[1])
for root, directories, files in os.walk(data_dir, topdown=True, followlinks=False):
    for name in directories + files:
        path = Path(root) / name
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise SystemExit(f"Refusing symlink inside SpoorTracker data directory: {path}")
        if not (stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode)):
            raise SystemExit(f"Refusing special file inside SpoorTracker data directory: {path}")
        if path.is_dir() and os.path.ismount(path):
            raise SystemExit(f"Refusing nested mount inside SpoorTracker data directory: {path}")
PY
}
validate_data_tree

docker compose --profile split stop spoortracker-frontend spoortracker-backend >/dev/null 2>&1 || true
docker compose --profile split rm -f spoortracker-frontend spoortracker-backend >/dev/null 2>&1 || true

if [ ! -f "$DATA_DIR/trains.db" ] && docker volume inspect "$LEGACY_DATA_VOLUME" >/dev/null 2>&1; then
  LEGACY_DATA_PATH="$(docker volume inspect "$LEGACY_DATA_VOLUME" --format '{{.Mountpoint}}')"
  if [ -d "$LEGACY_DATA_PATH" ] && find "$LEGACY_DATA_PATH" -mindepth 1 -maxdepth 1 | grep -q .; then
    if find "$DATA_DIR" -mindepth 1 -maxdepth 1 | grep -q .; then
      echo "Skipping legacy volume migration because the target data directory is not empty: $DATA_DIR"
    else
      echo "Migrating legacy Compose data volume to empty target: $DATA_DIR"
      cp -a "$LEGACY_DATA_PATH"/. "$DATA_DIR"/
    fi
  fi
fi

# A legacy migration is another validation-to-use transition and may have
# introduced new filesystem objects. Revalidate before auth.db is opened.
validate_data_tree

if [ -f "$DATA_DIR/auth.db" ]; then
  ADMIN_USERNAME="$ADMIN_USERNAME" ADMIN_PASSWORD="$ADMIN_PASSWORD" AUTH_DB_PATH="$DATA_DIR/auth.db" python3 - <<'PY'
import hashlib
import os
import secrets
import sqlite3
from datetime import datetime, timezone

username = os.environ["ADMIN_USERNAME"].strip()
password = os.environ["ADMIN_PASSWORD"].strip()
path = os.environ["AUTH_DB_PATH"]
email = username if "@" in username else None

if len(username) < 2:
    raise SystemExit("ADMIN_USERNAME must contain at least 2 characters")
if len(password) < 8:
    raise SystemExit("ADMIN_PASSWORD must contain at least 8 characters")

salt = secrets.token_hex(16)
digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
password_hash = f"{salt}${digest.hex()}"

with sqlite3.connect(path, timeout=10) as conn:
    conn.execute("PRAGMA journal_mode=WAL")
    row = conn.execute(
        """
        SELECT id FROM users
        WHERE username=? COLLATE NOCASE
           OR (? IS NOT NULL AND email=? COLLATE NOCASE)
        ORDER BY CASE WHEN username=? COLLATE NOCASE THEN 0 ELSE 1 END
        LIMIT 1
        """,
        (username, email, email, username),
    ).fetchone()
    if row:
        conn.execute(
            """
            UPDATE users
            SET username=?, email=COALESCE(?, email), password_hash=?, role='admin', is_active=1
            WHERE id=?
            """,
            (username, email, password_hash, row[0]),
        )
        conn.execute("DELETE FROM sessions WHERE user_id=?", (row[0],))
    else:
        conn.execute(
            """
            INSERT INTO users (username, email, password_hash, role, is_active, created_at)
            VALUES (?, ?, ?, 'admin', 1, ?)
            """,
            (username, email, password_hash, datetime.now(timezone.utc).isoformat()),
        )
    conn.commit()
print("Synced Unraid admin credentials in auth.db")
PY
fi

# Dockerfile.unraid runs as this fixed non-root identity. The tree was already
# proven to contain only ordinary files and directories above. Check once more
# after the auth migration before traversing it for the ownership hand-off.
validate_data_tree
find "$DATA_DIR" -xdev -exec chown -h "$RUNTIME_UID:$RUNTIME_GID" {} +

docker build \
  --build-arg "VITE_MAP_TILE_URL=${VITE_MAP_TILE_URL:-}" \
  --build-arg "VITE_MAP_ATTRIBUTION_TEXT=${VITE_MAP_ATTRIBUTION_TEXT:-}" \
  --build-arg "VITE_MAP_ATTRIBUTION_URL=${VITE_MAP_ATTRIBUTION_URL:-}" \
  --build-arg "SPOORTRACK_RUNTIME_UID=$RUNTIME_UID" \
  --build-arg "SPOORTRACK_RUNTIME_GID=$RUNTIME_GID" \
  -f Dockerfile.unraid \
  -t "$IMAGE" \
  .

ROLLBACK_CONTAINER=""
OLD_WAS_RUNNING="false"
OLD_CONTAINER_ID=""
NEW_CONTAINER_ID=""

restore_previous_container() {
  if [ -n "$NEW_CONTAINER_ID" ]; then
    docker rm -f "$NEW_CONTAINER_ID" >/dev/null 2>&1 || true
    NEW_CONTAINER_ID=""
  fi
  if [ -n "$ROLLBACK_CONTAINER" ] && docker container inspect "$ROLLBACK_CONTAINER" >/dev/null 2>&1; then
    docker rename "$ROLLBACK_CONTAINER" "$CONTAINER_NAME"
    if [ "$OLD_WAS_RUNNING" = "true" ]; then
      docker start "$CONTAINER_NAME" >/dev/null
    fi
    echo "Restored previous SpoorTracker container after failed deployment." >&2
    ROLLBACK_CONTAINER=""
  elif [ -n "$OLD_CONTAINER_ID" ] && [ "$OLD_WAS_RUNNING" = "true" ] \
    && docker container inspect "$OLD_CONTAINER_ID" >/dev/null 2>&1; then
    docker start "$OLD_CONTAINER_ID" >/dev/null 2>&1 || true
  fi
}

DEPLOYMENT_COMMITTED="false"
deployment_exit_handler() {
  status=$?
  trap - EXIT
  if [ "$status" -ne 0 ] && [ "$DEPLOYMENT_COMMITTED" != "true" ]; then
    restore_previous_container
  fi
  exit "$status"
}
trap deployment_exit_handler EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

if docker container inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
  OLD_CONTAINER_ID="$(docker inspect --format '{{.Id}}' "$CONTAINER_NAME")"
  OWNER_LABEL="$(docker inspect --format '{{ index .Config.Labels "org.spoortracker.application" }}' "$OLD_CONTAINER_ID" 2>/dev/null || true)"
  LEGACY_COMMIT_LABEL="$(docker inspect --format '{{ index .Config.Labels "org.spoortracker.commit" }}' "$OLD_CONTAINER_ID" 2>/dev/null || true)"
  if [ "$OWNER_LABEL" != "spoortracker" ] && { [ -z "$LEGACY_COMMIT_LABEL" ] || [ "$LEGACY_COMMIT_LABEL" = "<no value>" ]; }; then
    if [ "$ALLOW_LEGACY_CONTAINER_REPLACEMENT" != "true" ]; then
      echo "Refusing to replace container '$CONTAINER_NAME': no SpoorTracker ownership label was found." >&2
      echo "For a reviewed one-time legacy migration, set SPOORTRACK_ALLOW_LEGACY_CONTAINER_REPLACEMENT=true." >&2
      exit 2
    fi
    echo "Accepting explicitly authorized one-time replacement of an unlabeled legacy container."
  fi

  OLD_WAS_RUNNING="$(docker inspect --format '{{.State.Running}}' "$OLD_CONTAINER_ID")"
  ROLLBACK_BASE="${CONTAINER_NAME}-predeploy-$(date +%Y%m%d%H%M%S)"
  ROLLBACK_CONTAINER="$ROLLBACK_BASE"
  suffix=0
  while docker container inspect "$ROLLBACK_CONTAINER" >/dev/null 2>&1; do
    suffix=$((suffix + 1))
    ROLLBACK_CONTAINER="$ROLLBACK_BASE-$suffix"
  done
  if [ "$OLD_WAS_RUNNING" = "true" ]; then
    docker stop --time 30 "$OLD_CONTAINER_ID" >/dev/null
  fi
  if ! docker rename "$OLD_CONTAINER_ID" "$ROLLBACK_CONTAINER"; then
    if [ "$OLD_WAS_RUNNING" = "true" ]; then
      docker start "$CONTAINER_NAME" >/dev/null || true
    fi
    echo "Could not preserve the previous SpoorTracker container; deployment aborted." >&2
    exit 1
  fi
fi

# Pass sensitive values through the deploy process environment, never as
# command-line values visible in a process listing.
export SPOORTRACK_DATA_DIR="/data"
export POLL_INTERVAL="${POLL_INTERVAL:-60}"
export ENABLE_RATE_LIMIT="${ENABLE_RATE_LIMIT:-true}"
export ADMIN_USERNAME ADMIN_PASSWORD WEBHOOK_SECRET AI_ANALYSIS_SECRET
export ALLOW_INSECURE_NO_AUTH="${ALLOW_INSECURE_NO_AUTH:-false}"
export SECURE_COOKIES="${SECURE_COOKIES:-false}"
export CORS_ORIGINS="${CORS_ORIGINS:-http://localhost:$HOST_WEB_PORT,http://127.0.0.1:$HOST_WEB_PORT}"
export TENANT_ID="${TENANT_ID:-}"
export CLIENT_ID="${CLIENT_ID:-}"
export CLIENT_SECRET="${CLIENT_SECRET:-}"
export AI_PROVIDER="${AI_PROVIDER:-ollama}"
export OLLAMA_BASE_URL="${OLLAMA_BASE_URL:-}"
export OLLAMA_MODEL="${OLLAMA_MODEL:-qwen3.5:4b}"
export USER_EMAIL="${USER_EMAIL:-}"
export MAIL_IMPORT_USER_ID="${MAIL_IMPORT_USER_ID:-}"
export WEBHOOK_URL="${WEBHOOK_URL:-http://127.0.0.1:8501/webhook/mail}"
export GTFS_FEED_PATH="${GTFS_FEED_PATH:-}"
export GTFS_FEED_URL="${GTFS_FEED_URL:-}"

if ! NEW_CONTAINER_ID="$(docker run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  --label "com.docker.compose.project=${COMPOSE_PROJECT_NAME:-spoortrack}" \
  --label "org.spoortracker.application=spoortracker" \
  --label "org.spoortracker.commit=${GITEA_COMMIT_SHA:-unknown}" \
  --label "org.opencontainers.image.revision=${GITEA_COMMIT_SHA:-unknown}" \
  --label net.unraid.docker.managed=dockerman \
  --label "net.unraid.docker.icon=$UNRAID_ICON_PATH" \
  --label "net.unraid.docker.webui=http://[IP]:[PORT:$HOST_WEB_PORT]/" \
  -p "$HOST_WEB_PORT:8080" \
  -v "$DATA_DIR:/data:rw" \
  -e SPOORTRACK_DATA_DIR \
  -e POLL_INTERVAL \
  -e ENABLE_RATE_LIMIT \
  -e ADMIN_USERNAME \
  -e ADMIN_PASSWORD \
  -e ALLOW_INSECURE_NO_AUTH \
  -e SECURE_COOKIES \
  -e CORS_ORIGINS \
  -e WEBHOOK_SECRET \
  -e TENANT_ID \
  -e CLIENT_ID \
  -e CLIENT_SECRET \
  -e AI_ANALYSIS_SECRET \
  -e AI_PROVIDER \
  -e OLLAMA_BASE_URL \
  -e OLLAMA_MODEL \
  -e USER_EMAIL \
  -e MAIL_IMPORT_USER_ID \
  -e WEBHOOK_URL \
  -e GTFS_FEED_PATH \
  -e GTFS_FEED_URL \
  --health-cmd "curl -f http://127.0.0.1:8080/health/ready >/dev/null 2>&1 || exit 1" \
  --health-interval 30s \
  --health-timeout 5s \
  --health-start-period 20s \
  --health-retries 3 \
  "$IMAGE")"; then
  echo "New SpoorTracker container could not be created; restoring the previous deployment." >&2
  restore_previous_container
  exit 1
fi

deadline=$((SECONDS + HEALTH_TIMEOUT_SECONDS))
deployment_healthy="false"
while [ "$SECONDS" -lt "$deadline" ]; do
  container_state="$(docker inspect --format '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "$NEW_CONTAINER_ID" 2>/dev/null || true)"
  case "$container_state" in
    "running healthy")
      deployment_healthy="true"
      break
      ;;
    exited*|dead*|removing*)
      break
      ;;
  esac
  sleep 2
done

if [ "$deployment_healthy" != "true" ]; then
  echo "New SpoorTracker container did not become healthy within ${HEALTH_TIMEOUT_SECONDS}s." >&2
  docker logs --tail 100 "$NEW_CONTAINER_ID" >&2 || true
  restore_previous_container
  exit 1
fi

if [ -n "$ROLLBACK_CONTAINER" ]; then
  docker rm "$ROLLBACK_CONTAINER" >/dev/null
  ROLLBACK_CONTAINER=""
fi
DEPLOYMENT_COMMITTED="true"
docker ps --filter "id=$NEW_CONTAINER_ID" --filter "health=healthy"
