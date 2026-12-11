from __future__ import annotations

import hashlib
import re
from pathlib import Path


def test_documented_station_snapshot_hashes_match_bundled_files() -> None:
    repository_root = Path(__file__).resolve().parents[3]
    documentation = (repository_root / "docs" / "data-sources.md").read_text(encoding="utf-8")
    assert "2.0.14" in documentation
    assert "c1967bff18088b45b6be369aba3faf96d4886f36" in documentation
    documented_hashes = dict(
        re.findall(r"\| `([^`]+\.csv)` \| `([0-9a-f]{64})` \|", documentation)
    )

    data_directory = repository_root / "spoortracker-backend" / "app"
    expected_files = {
        "stations.csv",
        "facilities.csv",
        "embarkment_statistics.csv",
    }

    assert documented_hashes.keys() == expected_files
    for filename, documented_hash in documented_hashes.items():
        # Git stores these text snapshots with LF endings, while a Windows
        # checkout may expose CRLF. Hash the canonical repository bytes so the
        # provenance gate is stable on every runner.
        canonical_bytes = (
            (data_directory / filename)
            .read_bytes()
            .replace(b"\r\n", b"\n")
            .replace(b"\r", b"\n")
        )
        actual_hash = hashlib.sha256(canonical_bytes).hexdigest()
        assert documented_hash == actual_hash, filename
