#!/usr/bin/env bash
set -euo pipefail
umask 077

DATA_DIR="${DATA_DIR:-./data}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
TS=$(date +%Y%m%d_%H%M%S)

if [[ ! -d "$DATA_DIR" ]]; then
  echo "Geen data-map gevonden: $DATA_DIR" >&2
  echo "Gebruik bv.: DATA_DIR=/mnt/user/appdata/spoortracker/data bash backup_data.sh" >&2
  exit 1
fi

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export DATA_DIR BACKUP_DIR SCRIPT_DIR
python3 - <<'PY'
import os
from pathlib import Path

source = Path(os.environ["DATA_DIR"])
backup_root = Path(os.environ["BACKUP_DIR"])
repo_root = Path(os.environ["SCRIPT_DIR"]).resolve()

if source.is_symlink():
    raise SystemExit(f"Data-map mag geen symlink zijn: {source}")
source_resolved = source.resolve(strict=True)
backup_resolved = backup_root.resolve(strict=False)
home = Path.home().resolve()
filesystem_root = Path(source_resolved.anchor).resolve()

if (
    source_resolved in {filesystem_root, home, repo_root}
    or source_resolved in home.parents
    or source_resolved in repo_root.parents
):
    raise SystemExit(f"Te breed bronpad voor backup geweigerd: {source_resolved}")

if (
    backup_resolved == source_resolved
    or source_resolved in backup_resolved.parents
    or backup_resolved in source_resolved.parents
):
    raise SystemExit("DATA_DIR en BACKUP_DIR mogen niet overlappen")
PY

mkdir -p "$BACKUP_DIR"
SNAPSHOT_DIR=$(mktemp -d)
TEMP_OUT=$(mktemp "$BACKUP_DIR/.spoortracker_data_${TS}.XXXXXX.tar.gz")
cleanup() {
  rm -rf -- "$SNAPSHOT_DIR"
  if [[ -n "${TEMP_OUT:-}" ]]; then
    rm -f -- "$TEMP_OUT"
  fi
}
trap cleanup EXIT

export DATA_DIR BACKUP_DIR SNAPSHOT_DIR
python3 - <<'PY'
import os
import shutil
import sqlite3
import stat
from pathlib import Path

source = Path(os.environ["DATA_DIR"])
backup_root = Path(os.environ["BACKUP_DIR"])
target = Path(os.environ["SNAPSHOT_DIR"])

if source.is_symlink():
    raise SystemExit(f"Data-map mag geen symlink zijn: {source}")
source_resolved = source.resolve(strict=True)
backup_resolved = backup_root.resolve()
if (
    backup_resolved == source_resolved
    or source_resolved in backup_resolved.parents
    or backup_resolved in source_resolved.parents
):
    raise SystemExit("DATA_DIR en BACKUP_DIR mogen niet overlappen")

for root, dir_names, file_names in os.walk(source_resolved, followlinks=False):
    for name in [*dir_names, *file_names]:
        candidate = Path(root) / name
        mode = candidate.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise SystemExit(f"Symlink in DATA_DIR geweigerd: {candidate.relative_to(source_resolved)}")
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise SystemExit(
                f"Niet-regulier item in DATA_DIR geweigerd: "
                f"{candidate.relative_to(source_resolved)}"
            )

for entry in source_resolved.iterdir():
    destination = target / entry.name
    if entry.name.endswith((".db-wal", ".db-shm")):
        continue
    if entry.is_file() and entry.suffix == ".db":
        src = sqlite3.connect(f"file:{entry}?mode=ro", uri=True, timeout=30)
        dst = sqlite3.connect(destination)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    elif entry.is_dir():
        shutil.copytree(entry, destination)
    elif entry.is_file():
        shutil.copy2(entry, destination)
PY

tar -czf "$TEMP_OUT" -C "$SNAPSHOT_DIR" .

# Publiceer pas nadat het volledige archief geschreven is. Een hardlink wordt
# atomisch aangemaakt en weigert een bestaand doel, zodat ook gelijktijdige
# backups nooit een eerder archief overschrijven.
OUT_BASE="$BACKUP_DIR/spoortracker_data_${TS}"
OUT_INDEX=0
while true; do
  if [[ "$OUT_INDEX" -eq 0 ]]; then
    OUT="${OUT_BASE}.tar.gz"
  else
    OUT="${OUT_BASE}_${OUT_INDEX}.tar.gz"
  fi
  if ln -- "$TEMP_OUT" "$OUT" 2>/dev/null; then
    rm -f -- "$TEMP_OUT"
    TEMP_OUT=""
    break
  fi
  if [[ -e "$OUT" || -L "$OUT" ]]; then
    OUT_INDEX=$((OUT_INDEX + 1))
    continue
  fi
  echo "Backup kon niet atomisch worden gepubliceerd: $OUT" >&2
  exit 1
done

echo "Backup gemaakt: $OUT"
