#!/usr/bin/env python3
"""Remove generated artifacts that should never be part of a SpoorTracker release zip."""
from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DIR_NAMES = {"__pycache__", ".pytest_cache"}
ROOT_DIRS = [
    REPO_ROOT / "dist",
    REPO_ROOT / ".vite-build",
    REPO_ROOT / "test-results",
    REPO_ROOT / "playwright-report",
]
SAFE_ROOT_DIR_PATTERNS = ["pytest_tmp*"]
SAFE_BACKEND_DIR_PATTERNS = ["pytest-cache-files-*"]
SAFE_ROOT_FILE_PATTERNS = ["audit-*.jpeg", "stitch-next-level-audit.jpeg"]
FILE_PATTERNS = ["*.pyc", "*.pyo"]
SKIP_DIR_NAMES = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "data",
    "backend-data",
    ".codex-reference",
    ".playwright-mcp",
}


def _is_ignored_untracked(path: Path) -> bool:
    """Return true only for an ignored path that contains no tracked files."""
    try:
        relative = path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return False
    if not relative or path.is_symlink():
        return False

    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--", relative],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
    )
    if ignored.returncode != 0:
        return False

    tracked = subprocess.run(
        ["git", "ls-files", "--cached", "--", relative, f"{relative}/**"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    return tracked.returncode == 0 and not tracked.stdout.strip()


def remove_artifacts() -> list[str]:
    """Remove reproducible build/test caches, never local runtime data.

    Databases, logs and exports may contain the operator's only copy of runtime
    data. They are ignored by Git and must not be deleted by a release audit.
    """
    removed: list[str] = []
    for path in ROOT_DIRS:
        if path.exists() and _is_ignored_untracked(path):
            shutil.rmtree(path)
            removed.append(path.relative_to(REPO_ROOT).as_posix())

    for pattern in SAFE_ROOT_DIR_PATTERNS:
        for path in REPO_ROOT.glob(pattern):
            if path.is_dir() and _is_ignored_untracked(path):
                shutil.rmtree(path)
                removed.append(path.relative_to(REPO_ROOT).as_posix())
    for pattern in SAFE_BACKEND_DIR_PATTERNS:
        for path in (REPO_ROOT / "spoortracker-backend").glob(pattern):
            if path.is_dir() and _is_ignored_untracked(path):
                shutil.rmtree(path)
                removed.append(path.relative_to(REPO_ROOT).as_posix())
    for pattern in SAFE_ROOT_FILE_PATTERNS:
        for path in REPO_ROOT.glob(pattern):
            if path.is_file() and _is_ignored_untracked(path):
                path.unlink()
                removed.append(path.relative_to(REPO_ROOT).as_posix())

    # Walk once and prune dependency/VCS trees before descending. Path.rglob()
    # still traverses ignored directories before callers can skip their yielded
    # entries, and repeating it for every file pattern made the RC cleanup take
    # minutes on Windows workspaces with a populated node_modules tree.
    for root, dir_names, file_names in os.walk(REPO_ROOT, topdown=True):
        dir_names[:] = [name for name in dir_names if name not in SKIP_DIR_NAMES]
        for name in list(dir_names):
            if name not in DIR_NAMES:
                continue
            path = Path(root) / name
            if not _is_ignored_untracked(path):
                continue
            shutil.rmtree(path)
            dir_names.remove(name)
            removed.append(path.relative_to(REPO_ROOT).as_posix())

        for name in file_names:
            if not any(fnmatch.fnmatch(name, pattern) for pattern in FILE_PATTERNS):
                continue
            path = Path(root) / name
            if not _is_ignored_untracked(path):
                continue
            path.unlink()
            removed.append(path.relative_to(REPO_ROOT).as_posix())
    return sorted(set(removed))


def main() -> int:
    for item in remove_artifacts():
        print(f"removed {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
