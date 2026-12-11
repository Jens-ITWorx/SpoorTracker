#!/usr/bin/env bash
set -euo pipefail

BACKUP_FILE="${BACKUP_FILE:-${1:-}}"
DATA_DIR="${DATA_DIR:-./data}"
FORCE_RESTORE="${FORCE_RESTORE:-false}"

if [[ -z "$BACKUP_FILE" ]]; then
  echo "Gebruik: BACKUP_FILE=/pad/spoortracker_data_YYYYMMDD_HHMMSS.tar.gz DATA_DIR=/pad/data bash restore_data.sh" >&2
  exit 2
fi
if [[ ! -f "$BACKUP_FILE" ]]; then
  echo "Backupbestand bestaat niet: $BACKUP_FILE" >&2
  exit 2
fi

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export DATA_DIR SCRIPT_DIR
DATA_DIR=$(
  python3 - <<'PY'
import os
from pathlib import Path

requested = Path(os.environ["DATA_DIR"]).expanduser()
repo_root = Path(os.environ["SCRIPT_DIR"]).resolve()

if requested.is_symlink():
    raise SystemExit(f"Symlink als hersteldoel geweigerd: {requested}")

target = requested.resolve(strict=False)
home = Path.home().resolve()
working_directory = Path.cwd().resolve()
filesystem_root = Path(target.anchor).resolve()
protected = {
    filesystem_root,
    home,
    repo_root,
    working_directory,
    *home.parents,
    *repo_root.parents,
    *working_directory.parents,
}
protected.update(
    filesystem_root / name
    for name in (
        "bin",
        "boot",
        "dev",
        "etc",
        "home",
        "lib",
        "lib64",
        "media",
        "mnt",
        "opt",
        "proc",
        "root",
        "run",
        "sbin",
        "srv",
        "sys",
        "tmp",
        "usr",
        "var",
    )
)

if target in protected:
    raise SystemExit(f"Te breed hersteldoel geweigerd: {target}")
if target.exists() and not target.is_dir():
    raise SystemExit(f"Hersteldoel bestaat maar is geen map: {target}")
if "\n" in str(target) or "\r" in str(target):
    raise SystemExit("Hersteldoel met regeleinde geweigerd")

print(target)
PY
)
export DATA_DIR

TARGET_PARENT=$(dirname -- "$DATA_DIR")
TARGET_NAME=$(basename -- "$DATA_DIR")
mkdir -p -- "$TARGET_PARENT"
CANONICAL_PARENT=$(cd -- "$TARGET_PARENT" && pwd -P)
if [[ "$CANONICAL_PARENT" != "$TARGET_PARENT" ]]; then
  echo "Bovenliggende doelmap veranderde tijdens validatie: $TARGET_PARENT" >&2
  exit 2
fi
validate_target_parent() {
  local phase="$1"
  local current_parent
  if ! current_parent=$(cd -- "$TARGET_PARENT" && pwd -P); then
    echo "Bovenliggende doelmap is niet meer bereikbaar $phase" >&2
    return 1
  fi
  if [[ "$current_parent" != "$CANONICAL_PARENT" ]]; then
    echo "Bovenliggende doelmap veranderde $phase" >&2
    return 1
  fi
}

STAGING=$(mktemp -d "$TARGET_PARENT/.${TARGET_NAME}.restore.XXXXXX")
KEEP_STAGING=false
cleanup() {
  if [[ "$KEEP_STAGING" != "true" && -d "$STAGING" ]]; then
    rm -rf -- "$STAGING"
  fi
}
trap cleanup EXIT

STAGING_PARENT=$(cd -- "$(dirname -- "$STAGING")" && pwd -P)
if [[ "$STAGING_PARENT" != "$CANONICAL_PARENT" ]]; then
  echo "Restore-staging ligt buiten de gevalideerde doelmap" >&2
  exit 2
fi

export BACKUP_FILE STAGING
python3 - <<'PY'
import os
import sqlite3
import tarfile
from pathlib import Path, PurePosixPath

archive = Path(os.environ["BACKUP_FILE"])
staging = Path(os.environ["STAGING"])

with tarfile.open(archive, "r:gz") as tf:
    members = tf.getmembers()
    max_files = int(os.environ.get("MAX_RESTORE_FILES", "100000"))
    max_bytes = int(os.environ.get("MAX_RESTORE_BYTES", str(20 * 1024**3)))
    if len(members) > max_files:
        raise SystemExit(f"Backup bevat te veel items: {len(members)} > {max_files}")
    total_bytes = sum(max(0, member.size) for member in members)
    if total_bytes > max_bytes:
        raise SystemExit(f"Uitgepakte backup is te groot: {total_bytes} > {max_bytes} bytes")
    seen_paths = set()
    for member in members:
        if "\\" in member.name:
            raise SystemExit(f"Backslash in archivepad geweigerd: {member.name}")
        pure = PurePosixPath(member.name)
        if pure.is_absolute() or ".." in pure.parts:
            raise SystemExit(f"Onveilig archivepad geweigerd: {member.name}")
        normalized = pure.as_posix().lstrip("./")
        if normalized in seen_paths:
            raise SystemExit(f"Dubbel archivepad geweigerd: {member.name}")
        seen_paths.add(normalized)
        if not (member.isfile() or member.isdir()):
            raise SystemExit(f"Niet-regulier archive-item geweigerd: {member.name}")
    tf.extractall(staging, members=members, filter="data")

for db_path in staging.rglob("*.db"):
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()
    finally:
        conn.close()
    if not result or str(result[0]).lower() != "ok":
        raise SystemExit(f"SQLite integrity_check mislukt voor {db_path}: {result}")
PY

validate_target_parent "vóór inspectie van het hersteldoel" || exit 4
if [[ -d "$DATA_DIR" ]] && [[ -n "$(find "$DATA_DIR" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]]; then
  if [[ "$FORCE_RESTORE" != "true" ]]; then
    echo "Doelmap is niet leeg: $DATA_DIR" >&2
    echo "Stop SpoorTracker en gebruik FORCE_RESTORE=true voor een gecontroleerde swap." >&2
    exit 3
  fi
fi

ROLLBACK=""
if [[ -e "$DATA_DIR" ]]; then
  validate_target_parent "vóór de rollback-swap" || exit 4
  ROLLBACK_BASE="${DATA_DIR}.pre_restore_$(date +%Y%m%d_%H%M%S)"
  ROLLBACK="$ROLLBACK_BASE"
  ROLLBACK_INDEX=0
  while [[ -e "$ROLLBACK" || -L "$ROLLBACK" ]]; do
    ROLLBACK_INDEX=$((ROLLBACK_INDEX + 1))
    ROLLBACK="${ROLLBACK_BASE}_${ROLLBACK_INDEX}"
  done
  if [[ "$(dirname -- "$ROLLBACK")" != "$CANONICAL_PARENT" ]]; then
    echo "Rollbackpad ligt buiten de gevalideerde doelmap" >&2
    exit 4
  fi
  # -T voorkomt dat een gelijktijdig aangemaakt doel als bovenliggende map wordt
  # behandeld. In dat geval faalt de swap veilig zonder bestaande data te mengen.
  mv -T -- "$DATA_DIR" "$ROLLBACK"
fi

validate_target_parent "vóór de restore-swap" || exit 4

if mv -T -- "$STAGING" "$DATA_DIR"; then
  KEEP_STAGING=true
  trap - EXIT
  echo "Restore voltooid: $DATA_DIR"
  if [[ -n "$ROLLBACK" ]]; then
    echo "Vorige data bewaard voor rollback: $ROLLBACK"
  fi
else
  echo "Restore-swap mislukt; probeer vorige data te herstellen." >&2
  if [[ -n "$ROLLBACK" && -d "$ROLLBACK" && ! -e "$DATA_DIR" ]]; then
    mv -T -- "$ROLLBACK" "$DATA_DIR" || true
  fi
  exit 4
fi
