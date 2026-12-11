#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT_DIR/spoortracker-backend"

cd "$BACKEND_DIR"
python -m compileall -q app
python -m pytest -q app/tests

cd "$ROOT_DIR"
pnpm install --frozen-lockfile
pnpm run lint
pnpm run typecheck
pnpm run build
pnpm test -- --run

if [[ "${RUN_E2E:-0}" == "1" ]]; then
  pnpm run test:e2e
fi

# Vite/pytest create release artifacts during validation. Keep source zips clean.
python "$ROOT_DIR/scripts/cleanup_artifacts.py"
python "$ROOT_DIR/scripts/release_audit.py"
