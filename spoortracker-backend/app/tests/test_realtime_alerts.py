from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.realtime_runtime.alerts import build_runtime_alerts


REQUIRED_ALERT_FIELDS = {
    "id",
    "type",
    "severity",
    "title",
    "description",
    "action_hint",
    "context",
}


def test_build_runtime_alerts_reports_degraded_network_from_health_status():
    alerts = build_runtime_alerts(
        {"delay_density": 0.1, "top_delay_trains": []},
        {"status": "degraded", "snapshot_age_s": 42},
    )

    assert [alert["id"] for alert in alerts] == ["network_degraded"]
    alert = alerts[0]
    assert REQUIRED_ALERT_FIELDS <= set(alert)
    assert alert["type"] == "network_degraded"
    assert alert["severity"] == "warning"
    assert alert["context"]["health_status"] == "degraded"
    assert alert["context"]["delay_density"] == 0.1
    assert alert["context"]["snapshot_age_s"] == 42


def test_build_runtime_alerts_reports_degraded_network_from_delay_density():
    alerts = build_runtime_alerts({"delay_density": 0.65, "top_delay_trains": []})

    assert [alert["id"] for alert in alerts] == ["network_degraded"]
    assert alerts[0]["context"]["health_status"] is None
    assert alerts[0]["context"]["delay_density"] == 0.65


def test_build_runtime_alerts_reports_top_severe_delay_trains_with_stable_ids():
    intelligence = {
        "delay_density": 0.2,
        "top_delay_trains": [
            {"id": "IC 1", "shortname": "IC 1", "delay_minutes": 22, "destination": "Gent"},
            {"id": "IC 2", "shortname": "IC 2", "delay_minutes": 14, "destination": "Brugge"},
            {"id": "IC 3", "shortname": "IC 3", "delay_minutes": 15, "destination": "Leuven"},
            {"id": "IC 4", "shortname": "IC 4", "delay_minutes": 18, "destination": "Oostende"},
            {"id": "IC 5", "shortname": "IC 5", "delay_minutes": 19, "destination": "Kortrijk"},
            {"id": "IC 6", "shortname": "IC 6", "delay_minutes": 20, "destination": "Hasselt"},
            {"id": "IC 7", "shortname": "IC 7", "delay_minutes": 21, "destination": "Namur"},
        ],
    }

    alerts = build_runtime_alerts(intelligence)

    assert [alert["id"] for alert in alerts] == [
        "severe_delay_train:IC 1",
        "severe_delay_train:IC 3",
        "severe_delay_train:IC 4",
        "severe_delay_train:IC 5",
        "severe_delay_train:IC 6",
    ]
    assert all(alert["type"] == "severe_delay_train" for alert in alerts)
    assert all(alert["severity"] == "critical" for alert in alerts)
    assert alerts[0]["context"] == {
        "train_id": "IC 1",
        "shortname": "IC 1",
        "delay_minutes": 22,
        "destination": "Gent",
        "next_stop": "",
    }


def test_build_runtime_alerts_reports_stale_runtime_after_other_alerts():
    alerts = build_runtime_alerts(
        {
            "delay_density": 0.8,
            "top_delay_trains": [{"id": "IC 9", "delay_minutes": 30}],
        },
        {"status": "stale", "snapshot_age_s": 180, "max_snapshot_age_s": 90},
    )

    assert [alert["id"] for alert in alerts] == [
        "network_degraded",
        "severe_delay_train:IC 9",
        "stale_runtime",
    ]
    assert alerts[-1]["type"] == "stale_runtime"
    assert alerts[-1]["severity"] == "warning"
    assert alerts[-1]["context"] == {
        "health_status": "stale",
        "snapshot_age_s": 180,
        "max_snapshot_age_s": 90,
    }


def test_build_runtime_alerts_returns_empty_list_for_healthy_or_malformed_input():
    malformed_inputs = [
        None,
        "broken",
        {"delay_density": "bad", "top_delay_trains": "bad"},
        {"top_delay_trains": [{"id": object(), "delay_minutes": object()}]},
    ]

    assert build_runtime_alerts({"delay_density": 0.1, "top_delay_trains": []}, {"status": "healthy"}) == []
    for value in malformed_inputs:
        assert build_runtime_alerts(value, {"status": object(), "snapshot_age_s": object()}) == []


def test_build_runtime_alerts_is_exported_from_runtime_package():
    from app.realtime_runtime import build_runtime_alerts as exported

    alerts = exported({"delay_density": 0.8, "top_delay_trains": []}, {"status": "healthy"})

    assert alerts[0]["id"] == "network_degraded"


if __name__ == "__main__":
    for name, value in list(globals().items()):
        if name.startswith("test_") and callable(value):
            value()
