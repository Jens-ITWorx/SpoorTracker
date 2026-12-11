"""The public disturbance feed distinguishes source failure from a quiet network."""
import asyncio
from unittest.mock import AsyncMock

import pytest

from app import poller
from app.services import external_service


@pytest.mark.parametrize(
    ("snapshot", "timestamp", "expected"),
    [([], 0.0, "unavailable"), ([], 1234567890.0, "stale"),
     ([{"id": "abc"}], 1234567890.0, "stale")],
)
def test_upstream_failure_preserves_last_observation(monkeypatch, snapshot, timestamp, expected):
    monkeypatch.setattr(poller, "get_disturbance_snapshot", lambda: (snapshot, timestamp))
    monkeypatch.setattr(external_service, "fetch_disturbances", AsyncMock(side_effect=TimeoutError))
    payload = asyncio.run(external_service.get_disturbance_payload())
    assert payload["disturbances"] == snapshot
    provenance = payload["meta"]["provenance"]
    assert provenance["freshness"] == expected
    assert provenance["upstream_status"] == "unavailable"
    assert bool(provenance["last_updated"]) == bool(timestamp)


def test_confirmed_empty_feed_replaces_older_alerts(monkeypatch):
    monkeypatch.setattr(poller, "get_disturbance_snapshot", lambda: ([{"id": "old"}], 1234567890.0))
    monkeypatch.setattr(external_service, "fetch_disturbances", AsyncMock(return_value=[]))
    payload = asyncio.run(external_service.get_disturbance_payload())
    assert payload["disturbances"] == []
    assert payload["meta"]["provenance"]["quality"] == "empty"
    assert payload["meta"]["provenance"]["upstream_status"] == "ok"
