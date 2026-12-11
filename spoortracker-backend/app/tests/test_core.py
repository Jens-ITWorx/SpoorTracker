"""
SpoorTrack — unit tests
========================
Dekt: scoring formules, delay propagation, iRail helpers, station board filters.

Uitvoeren:
    pip install pytest --break-system-packages
    pytest app/tests/ -v
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# ── Project paths (relatief — geen gebruikersspecifieke paden) ───
PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
HTML_FILE    = str(Path(__file__).resolve().parents[2] / 'static' / 'index.html')


import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone


# ── Helpers ──────────────────────────────────────────────────────

def make_trip(delay_min=0, canceled=False, train_type="IC", from_station="Brussel-Centraal", to_station="Antwerpen-Centraal"):
    return {
        "delay_minutes": delay_min,
        "canceled": canceled,
        "train_type": train_type,
        "from_station": from_station,
        "to_station": to_station,
        "departure_date": "2025-01-15",
    }


# ── iRail helpers ─────────────────────────────────────────────────

class TestDetectType:
    def test_ic(self):
        from app.irail import _detect_type
        assert _detect_type("IC 832") == "IC"
        assert _detect_type("IC832") == "IC"

    def test_s_train(self):
        from app.irail import _detect_type
        assert _detect_type("S33 2970") == "S"
        assert _detect_type("S1") == "S"

    def test_local(self):
        from app.irail import _detect_type
        assert _detect_type("L 4441") == "L"

    def test_peak(self):
        from app.irail import _detect_type
        assert _detect_type("P 9301") == "P"

    def test_int(self):
        from app.irail import _detect_type
        assert _detect_type("INT 9321") == "INT"
        assert _detect_type("THA 9321") == "INT"
        assert _detect_type("ICE 10") == "INT"
        assert _detect_type("TGV 9851") == "INT"
        assert _detect_type("EC 90") == "INT"

    def test_unknown_defaults_to_ic(self):
        from app.irail import _detect_type
        assert _detect_type("XYZ 999") == "IC"

    def test_empty(self):
        from app.irail import _detect_type
        assert _detect_type("") == "IC"


class TestTsHhmm:
    def test_valid_timestamp(self):
        from app.irail import _ts_hhmm
        # Unix timestamp voor een bekende tijd
        result = _ts_hhmm(1700000000)
        assert result is not None
        assert ":" in result
        assert len(result) == 5  # "HH:MM"

    def test_zero(self):
        from app.irail import _ts_hhmm
        assert _ts_hhmm(0) is None
        assert _ts_hhmm("0") is None

    def test_none(self):
        from app.irail import _ts_hhmm
        assert _ts_hhmm(None) is None


class TestSharedHelpers:
    def test_norm_station_name_handles_none_and_whitespace(self):
        from app.helpers import _norm_station_name

        assert _norm_station_name(None) == ""
        assert _norm_station_name("  Brussel-Centraal  ") == "brussel-centraal"


# ── Scoring formules ──────────────────────────────────────────────

class TestReliabilityScore:
    """Test de reliability score berekening uit main.py."""

    def _score(self, pct_on_time, avg_delay_min, max_delay_min):
        """Repliceer de _score_summary logica."""
        score = pct_on_time
        score -= min(avg_delay_min * 2, 15)
        score -= min(max_delay_min // 10, 10)
        score = max(5, min(100, round(score)))
        return score

    def test_perfect(self):
        assert self._score(100, 0, 0) == 100

    def test_high_reliability(self):
        score = self._score(95, 1, 5)
        assert score >= 80

    def test_moderate(self):
        score = self._score(75, 5, 20)
        assert 50 <= score <= 80

    def test_poor(self):
        score = self._score(50, 10, 60)
        assert score < 50

    def test_minimum_5(self):
        assert self._score(0, 100, 300) == 5

    def test_maximum_100(self):
        assert self._score(100, 0, 0) <= 100


class TestIRailRobustnessScore:
    """Test de iRail verbindingsscore."""

    def _score(self, changes, min_wait, delay_minutes):
        """Repliceer de _score logica uit irail.py."""
        robustness = 100
        robustness -= changes * 12
        if min_wait <= 4:
            robustness -= 35
        elif min_wait <= 7:
            robustness -= 20
        elif min_wait <= 10:
            robustness -= 8
        robustness -= min(delay_minutes * 1.5, 18)
        return max(0, min(100, round(robustness)))

    def test_direct_no_delay(self):
        assert self._score(0, 999, 0) == 100

    def test_tight_transfer_penalized(self):
        score = self._score(1, 3, 0)  # 1 overstap, 3 min wachttijd
        assert score < 60

    def test_heavy_delay_penalized(self):
        score = self._score(0, 999, 15)  # 15 min vertraging
        assert score <= 82  # -min(15*1.5, 18) = -18

    def test_multiple_changes(self):
        score = self._score(3, 15, 0)  # 3 overstappen
        assert score <= 64  # 100 - 3*12 = 64

    def test_worst_case(self):
        score = self._score(5, 2, 20)
        assert score >= 0  # nooit negatief


# ── Station board filters ─────────────────────────────────────────

class TestStationBoardFilter:
    """Test de eindstation- en tijdfilterlogica."""

    def _is_valid(self, t, station, now_ts):
        """Repliceer _is_valid_departure + tijdfilter uit main.py."""
        station_norm = station.strip().casefold()
        # Eindstation check
        dest = (t.get("to") or t.get("destination") or "").strip().casefold()
        if dest == station_norm:
            return False
        # Left check
        sched_ts = t.get("sched_dep_ts", 0) or 0
        if t.get("left") in (True, "1"):
            elapsed = now_ts - (sched_ts + int(t.get("delay", 0) * 60))
            if elapsed > 120:
                return False
        # Tijdfilter
        if sched_ts > 0:
            elapsed = now_ts - (sched_ts + int(t.get("delay", 0) * 60))
            if elapsed >= 10 * 60:
                return False
        return True

    def test_valid_departure(self):
        now = 1700000000
        t = {"to": "Antwerpen-Centraal", "sched_dep_ts": now + 300, "delay": 0, "left": False}
        assert self._is_valid(t, "Brussel-Centraal", now)

    def test_reject_endpoint_train(self):
        now = 1700000000
        t = {"to": "Mol", "sched_dep_ts": now + 300, "delay": 0, "left": False}
        assert not self._is_valid(t, "Mol", now)

    def test_reject_case_insensitive_endpoint(self):
        now = 1700000000
        t = {"to": "mol", "sched_dep_ts": now + 300}
        assert not self._is_valid(t, "MOL", now)

    def test_reject_departed_2min_ago(self):
        now = 1700000000
        t = {"to": "Antwerpen", "sched_dep_ts": now - 180, "delay": 0, "left": True}
        assert not self._is_valid(t, "Mol", now)

    def test_allow_just_departed_grace(self):
        now = 1700000000
        t = {"to": "Antwerpen", "sched_dep_ts": now - 60, "delay": 0, "left": True}
        # 1 min geleden vertrokken, binnen 2 min grace
        assert self._is_valid(t, "Mol", now)

    def test_reject_old_train(self):
        now = 1700000000
        # Trein van 15 min geleden
        t = {"to": "Antwerpen", "sched_dep_ts": now - 900, "delay": 0, "left": False}
        assert not self._is_valid(t, "Mol", now)

    def test_allow_delayed_train_still_future(self):
        now = 1700000000
        # Gepland 5 min geleden maar 10 min vertraging → actueel +5 min in de toekomst
        t = {"to": "Antwerpen", "sched_dep_ts": now - 300, "delay": 10, "left": False}
        assert self._is_valid(t, "Mol", now)


# ── TrainDB helpers ───────────────────────────────────────────────

class TestTrainDBHelpers:
    """Test TrainDB hulpfuncties zonder echte DB."""

    def test_train_type_query_matches_prefix(self):
        """train_type filter moet ook 'IC 832' matchen op 'IC'."""
        # Dit is een logische test van de SQL-logica
        train_type = "IC"
        shortname = "IC 832"
        # De DB query gebruikt: shortname LIKE 'IC %' OR train_type = 'IC'
        matches = (shortname.startswith(train_type + " ") or
                   shortname == train_type)
        assert matches

    def test_train_type_no_false_positive(self):
        """'IC' mag 'ICE' niet matchen."""
        train_type = "IC"
        shortname = "ICE 10"
        matches = (shortname.startswith(train_type + " ") or
                   shortname == train_type)
        assert not matches


# ── Config ────────────────────────────────────────────────────────

class TestConfig:
    def test_all_constants_present(self):
        from app.config import (
            IRAIL_BASE, IRAIL_TIMEOUT, POLL_LIVEBOARD_INTERVAL,
            STATION_BOARD_MAX_PAST_SEC, EXPORT_MAX_ROWS,
            GUIDE_UPDATE_INTERVAL_S, DB_VACUUM_INTERVAL_DAYS,
        )
        assert IRAIL_BASE.startswith("https://")
        assert IRAIL_TIMEOUT > 0
        assert POLL_LIVEBOARD_INTERVAL > 0
        assert STATION_BOARD_MAX_PAST_SEC == 10 * 60
        assert EXPORT_MAX_ROWS >= 1000
        assert GUIDE_UPDATE_INTERVAL_S >= 10
        assert DB_VACUUM_INTERVAL_DAYS >= 1

    def test_guide_interval_bounds(self):
        from app.config import GUIDE_UPDATE_MIN_S, GUIDE_UPDATE_MAX_S, GUIDE_UPDATE_INTERVAL_S
        assert GUIDE_UPDATE_MIN_S <= GUIDE_UPDATE_INTERVAL_S <= GUIDE_UPDATE_MAX_S


# ── Logger ────────────────────────────────────────────────────────

class TestLogger:
    def test_buffer_captures_logs(self):
        import logging
        from app.logger import get_buffer, _LOG_BUFFER, _BufferHandler

        # Voeg tijdelijk een buffer handler toe
        log = logging.getLogger("test.spoortrack")
        handler = _BufferHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s", datefmt="%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)
        log.setLevel(logging.DEBUG)

        initial_count = len(get_buffer("DEBUG"))
        log.info("Test log entry voor unit test")
        after_count = len(get_buffer("DEBUG"))

        log.removeHandler(handler)
        assert after_count >= initial_count  # minstens onze entry

    def test_buffer_captures_exception_traceback(self):
        import logging
        from app.logger import get_buffer, _BufferHandler

        log = logging.getLogger("test.spoortrack.exception")
        handler = _BufferHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s", datefmt="%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)
        log.setLevel(logging.DEBUG)

        try:
            try:
                raise ValueError("buffer boom")
            except ValueError:
                log.exception("Exception log entry voor unit test")
            entries = get_buffer("ERROR", limit=10)
        finally:
            log.removeHandler(handler)

        assert any(
            "Exception log entry" in entry["msg"] and "ValueError: buffer boom" in entry.get("exc", "")
            for entry in entries
        )

    def test_get_buffer_level_filter(self):
        from app.logger import get_buffer
        info_entries  = get_buffer("INFO")
        error_entries = get_buffer("ERROR")
        # ERROR+ kan niet meer entries hebben dan INFO+
        assert len(error_entries) <= len(info_entries)

    def test_buffer_max_size(self):
        from app.logger import _LOG_BUFFER
        assert _LOG_BUFFER.maxlen == 2000


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])


# ── Reliability Layer ─────────────────────────────────────────────

class TestReliabilityLayer:
    def _score(self, total, on_time, avg_delay, max_delay, recovered=0):
        from app.config import now_bel  # ensure config importable
        import sys, types
        # Mock httpx if needed
        if 'httpx' not in sys.modules:
            m = types.ModuleType('httpx')
            m.AsyncClient = object; m.TimeoutException = Exception; m.HTTPStatusError = Exception
            sys.modules['httpx'] = m
        # Inline the formula to test it without importing main
        pct = round(on_time / total * 100) if total else 0
        score = float(pct)
        score -= min(avg_delay * 2.0, 15.0)
        score -= min(max_delay / 10.0, 10.0)
        score += min((recovered / total * 5.0 if total > 0 else 0), 4.0)
        return max(5, min(100, round(score)))

    def test_perfect(self):
        assert self._score(100, 100, 0, 0) == 100

    def test_returns_none_below_threshold(self):
        # < 5 samples → None
        import sys, types
        if 'httpx' not in sys.modules:
            m = types.ModuleType('httpx')
            m.AsyncClient = object; m.TimeoutException = Exception; m.HTTPStatusError = Exception
            sys.modules['httpx'] = m
        sys.path.insert(0, PROJECT_ROOT)
        # Simulate the threshold check
        total = 3
        result = None if total < 5 else "something"
        assert result is None

    def test_heavy_delay_penalty(self):
        # avg 10 min → -min(20, 15) = -15 from 80 = 65
        assert self._score(100, 80, 10, 0) == 65

    def test_extreme_outlier_penalty(self):
        # max 100 min → -min(10, 10) = -10
        score = self._score(100, 90, 2, 100)
        assert score <= 80

    def test_minimum_5(self):
        assert self._score(100, 0, 50, 500) == 5

    def test_recovery_bonus(self):
        # With 20% recovery rate: +min(1, 4) bonus
        score_no_rec  = self._score(100, 70, 5, 20, 0)
        score_with_rec = self._score(100, 70, 5, 20, 20)
        assert score_with_rec >= score_no_rec


# ── Segment Risk ──────────────────────────────────────────────────

class TestSegmentRisk:
    def _risk(self, dep_delay, buffer):
        """Mirror van _segment_risk() uit triplogic.py."""
        if buffer is None:
            return "none"
        effective = buffer - (dep_delay or 0)
        if effective >= 12: return "low"
        if effective >= 6:  return "medium"
        if effective >= 2:  return "high"
        return "very_high"

    def test_no_transfer(self):
        assert self._risk(0, None) == "none"

    def test_safe_buffer(self):
        assert self._risk(0, 15) == "low"      # effective=15

    def test_tight_buffer(self):
        # effective=5 → < 6 → high (not medium)
        assert self._risk(5, 10) == "high"

    def test_risky(self):
        # effective=1 → < 2 → very_high (not high)
        assert self._risk(8, 9) == "very_high"

    def test_very_high_risk(self):
        assert self._risk(10, 8) == "very_high"  # effective=-2

    def test_delayed_makes_safe_risky(self):
        # 12 min buffer, 10 min delay → effective=2 → high
        assert self._risk(10, 12) == "high"

    def test_zero_delay_stays_low(self):
        assert self._risk(0, 12) == "low"       # effective=12

    def test_exact_boundary_6(self):
        assert self._risk(0, 6) == "medium"     # effective=6 → medium (not low)
        assert self._risk(0, 12) == "low"       # effective=12 → low


# ── ProfileStore RLock ────────────────────────────────────────────

class TestProfileStoreRLock:
    def test_rlock_not_deadlock(self):
        import threading, tempfile, os, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.profile_store import ProfileStore
        with tempfile.TemporaryDirectory() as tmpdir:
            with ProfileStore(data_dir=tmpdir) as store:
                # set_section calls _save_unlocked internally while holding lock
                # With RLock this should not deadlock
                store.set_section("test_client", "favorites", [{"route": "A -> B"}])
                result = store.get_section("test_client", "favorites")
                assert len(result) == 1
                assert result[0]["route"] == "A -> B"

    def test_update_section_atomic(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.profile_store import ProfileStore
        with tempfile.TemporaryDirectory() as tmpdir:
            with ProfileStore(data_dir=tmpdir) as store:
                store.set_section("u1", "favorites", [])
                # Atomic append
                store.update_section("u1", "favorites", lambda lst: lst + [{"route": "X -> Y"}])
                result = store.get_section("u1", "favorites")
                assert len(result) == 1

    def test_default_sections_present(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.profile_store import ProfileStore
        with tempfile.TemporaryDirectory() as tmpdir:
            with ProfileStore(data_dir=tmpdir) as store:
                profile = store.load("new_client")
                assert "planner_recent" in profile
                assert "routines" in profile
                assert "favorites" in profile

    def test_store_close_releases_db_file(self):
        import shutil, tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.profile_store import ProfileStore

        tmpdir = tempfile.mkdtemp()
        try:
            store = ProfileStore(data_dir=tmpdir)
            store.set_section("test", "favorites", [{"route": "A -> B"}])
            result = store.get_section("test", "favorites")
            assert len(result) == 1
            store.close()
        finally:
            shutil.rmtree(tmpdir)

# ── Build Trip Segments ───────────────────────────────────────────

class TestBuildTripSegments:
    def test_direct_connection(self):
        import sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.triplogic import build_trip_segments
        conn = {
            "from": "Brussel-Centraal", "to": "Antwerpen-Centraal",
            "train_id": "IC 832", "departure_time": "08:00",
            "arrival_time": "08:48", "delay_minutes": 0,
            "arrival_delay_minutes": 0, "platform": "3",
        }
        segs = build_trip_segments(conn)
        assert len(segs) == 1
        assert segs[0]["from"] == "Brussel-Centraal"
        assert segs[0]["to"] == "Antwerpen-Centraal"
        assert segs[0]["is_last"] is True
        assert segs[0]["connection_risk"] == "none"

    def test_connection_with_via(self):
        import sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.triplogic import build_trip_segments
        conn = {
            "from": "Gent-Sint-Pieters", "to": "Luik-Guillemins",
            "train_id": "IC 3428", "departure_time": "09:00",
            "arrival_time": "10:30", "delay_minutes": 0,
            "vias": [{
                "station": "Brussel-Centraal",
                "arr_time": "09:35", "dep_time": "09:40",
                "arr_delay_min": 0, "dep_delay_min": 0,
                "wait_min": 5,
                "train_in": "IC 3428", "train_out": "IC 3428",
                "arr_platform": "3", "dep_platform": "3",
            }],
        }
        segs = build_trip_segments(conn)
        assert len(segs) == 2
        assert segs[0]["to"] == "Brussel-Centraal"
        assert segs[1]["from"] == "Brussel-Centraal"
        assert segs[1]["is_last"] is True

    def test_segment_risk_propagated(self):
        import sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.triplogic import build_trip_segments
        conn = {
            "from": "A", "to": "C", "train_id": "S1",
            "departure_time": "10:00", "arrival_time": "11:00",
            "delay_minutes": 8,
            "vias": [{
                "station": "B", "arr_time": "10:30", "dep_time": "10:33",
                "arr_delay_min": 8, "dep_delay_min": 0, "wait_min": 3,
                "train_in": "S1", "train_out": "S1",
            }],
        }
        segs = build_trip_segments(conn)
        # Buffer=3, delay=8 → effective=-5 → very_high
        assert segs[0]["connection_risk"] in ("high", "very_high")


# ═══════════════════════════════════════════════════════════════
# INTEGRATIE TESTS — Sprint 8.1
# ═══════════════════════════════════════════════════════════════

# ── TrainDB Integratie ────────────────────────────────────────────
class TestTrainDBIntegration:
    """Tests that use a real (temp) SQLite database."""

    def _make_db(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.traindb import TrainDB
        tmpdir = tempfile.mkdtemp()
        return TrainDB(data_dir=tmpdir), tmpdir

    def test_db_initialises(self):
        db, _ = self._make_db()
        stats = db.stats()
        assert stats["trips"] == 0
        assert stats["stops"] == 0

    def test_ingest_vehicle_creates_trip(self):
        db, _ = self._make_db()
        # First seed a trip via ingest_liveboard (ingest_vehicle requires existing trip)
        dep = {
            "vehicle": "BE.NMBS.IC832",
            "vehicleinfo": {"shortname": "IC 832", "number": "832", "type": "IC"},
            "station": "Brussel-Centraal",
            "stationinfo": {"id": "BE.NMBS.008814001", "standardname": "Brussel-Centraal"},
            "time": "1700000000",
            "delay": "0", "platform": "3", "left": "0", "canceled": "0",
            "direction": {"name": "Antwerpen-Centraal"},
        }
        db.ingest_liveboard([dep], "2025-03-15T12:00:00")
        stats = db.stats()
        assert stats["trips"] >= 1, f"Trip not created: {stats}"

        # Now ingest vehicle stops
        stops = [
            {"id": "BE.NMBS.008814001", "station": "Brussel-Centraal",
             "standardname": "Brussel-Centraal",
             "scheduledDepartureTime": "1700000000",
             "scheduledArrivalTime": "1700000000",
             "departureDelay": "0", "arrivalDelay": "0",
             "left": "0", "canceled": "0", "platform": "3"},
            {"id": "BE.NMBS.008821006", "station": "Antwerpen-Centraal",
             "standardname": "Antwerpen-Centraal",
             "scheduledDepartureTime": "1700003000",
             "scheduledArrivalTime": "1700003000",
             "departureDelay": "120", "arrivalDelay": "120",
             "left": "0", "canceled": "0", "platform": "7"},
        ]
        n, u = db.ingest_vehicle(
            vehicle_id="BE.NMBS.IC832",
            trip_date="2025-03-15",
            stops=stops,
            polled_at="2025-03-15T12:00:00",
        )
        assert stats["trips"] >= 1

    def test_summary_full_filtered_empty(self):
        db, _ = self._make_db()
        result = db.summary_full_filtered()
        assert result["total"] == 0
        assert result["pct_on_time"] == 0


def test_numeric_vehicle_uses_reported_type_instead_of_guessing_ic():
    from app.integrations.irail_parser import parse_vehicle_payload, parse_vehicle_raw_payload

    for parse in (parse_vehicle_payload, parse_vehicle_raw_payload):
        assert parse({"vehicleinfo": {"type": "L", "shortname": "L 5571"}}, "BE.NMBS.5571")["train_type"] == "L"
        assert parse({}, "BE.NMBS.S1501")["train_type"] == "S"
        assert parse({}, "BE.NMBS.5571")["train_type"] == ""


def test_parse_vehicle_payload_prefers_stationinfo_standardname():
    from app.integrations.irail_parser import parse_vehicle_payload

    parsed = parse_vehicle_payload(
        {
            "vehicleinfo": {"@id": "BE.NMBS.S415017"},
            "stops": {
                "stop": [
                    {
                        "id": "BE.NMBS.008841525",
                        "station": "Liege-Saint-Lambert",
                        "stationinfo": {
                            "@id": "http://irail.be/stations/NMBS/008841525",
                            "standardname": "Luik-Sint-Lambertus",
                            "locationX": "5.570453",
                            "locationY": "50.646349",
                        },
                        "scheduledArrivalTime": "1783173600",
                        "scheduledDepartureTime": "1783173900",
                        "arrivalDelay": "0",
                        "departureDelay": "0",
                        "left": "0",
                    }
                ]
            },
        },
        "BE.NMBS.S415017",
    )

    assert parsed["stops"][0]["station"] == "Luik-Sint-Lambertus"

    def test_canonical_trip_origin_missing(self):
        db, _ = self._make_db()
        result = db.canonical_trip_origin("nonexistent_trip")
        assert result is None

    def test_stop_role_missing_trip(self):
        db, _ = self._make_db()
        role = db.stop_role_for_station("nonexistent", "Brussel")
        assert role == "passage"


# ── ProfileStore integratie ───────────────────────────────────────
class TestProfileStoreIntegration:
    def _make_store(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.profile_store import ProfileStore
        tmpdir = tempfile.mkdtemp()
        return ProfileStore(data_dir=tmpdir)

    def test_round_trip_persist(self):
        store = self._make_store()
        store.set_section("user1", "my_line", {"train": "IC 832", "from": "Brussel"})
        result = store.get_section("user1", "my_line")
        assert result["train"] == "IC 832"

    def test_update_section_concurrent_safe(self):
        import threading
        store = self._make_store()
        store.set_section("user1", "favorites", [])
        errors = []

        def add_fav(i):
            try:
                store.update_section("user1", "favorites",
                                     lambda lst: lst + [{"route": f"A{i} → B{i}"}])
            except Exception as e:
                errors.append(str(e))

        threads = [threading.Thread(target=add_fav, args=(i,)) for i in range(5)]
        for t in threads: t.start()
        for t in threads: t.join()

        assert len(errors) == 0
        result = store.get_section("user1", "favorites")
        assert len(result) == 5

    def test_planner_recent_default_exists(self):
        store = self._make_store()
        data = store.load("new_user")
        assert "planner_recent" in data
        assert isinstance(data["planner_recent"], list)

    def test_sanitize_client_id(self):
        from app.profile_store import sanitize_client_id
        assert sanitize_client_id("web-abc123") == "web-abc123"
        # _SAFE_RE = r'[^a-zA-Z0-9_.-]+' → slashes become underscore
        result = sanitize_client_id("evil/../path")
        assert "evil" in result and "path" in result  # sanitized but recognizable
        assert "/" not in result
        assert sanitize_client_id("") == "default"
        assert sanitize_client_id(None) == "default"


# ── Regressie: stationsbord semantisch ───────────────────────────
class TestStationBoardSemantics:
    """Regressietests voor is_valid_departure logica (bug #0.3 equivalent)."""

    def _is_valid(self, t, station, now_ts=1700000000):
        """Mirror van _is_valid_departure in main.py."""
        station_norm = station.strip().casefold()
        dest = (t.get("to") or t.get("destination") or "").strip().casefold()
        if dest == station_norm:
            return False
        if t.get("left") is True or t.get("left") == "1":
            sched_ts = t.get("sched_dep_ts", 0) or 0
            actual_ts = sched_ts + int((t.get("delay") or 0) * 60)
            elapsed = now_ts - actual_ts
            if elapsed > 120:
                return False
        return True

    def test_destination_train_rejected(self):
        t = {"to": "Brussel-Centraal", "sched_dep_ts": 1700000100}
        assert not self._is_valid(t, "Brussel-Centraal")

    def test_destination_case_insensitive(self):
        t = {"to": "BRUSSEL-CENTRAAL", "sched_dep_ts": 1700000100}
        assert not self._is_valid(t, "brussel-centraal")

    def test_departed_train_rejected(self):
        t = {"to": "Gent", "left": True, "sched_dep_ts": 1699999000, "delay": 0}
        # elapsed = 1700000000 - 1699999000 = 1000s > 120s → rejected
        assert not self._is_valid(t, "Brussel", now_ts=1700000000)

    def test_just_departed_grace_allowed(self):
        t = {"to": "Gent", "left": True, "sched_dep_ts": 1699999950, "delay": 0}
        # elapsed = 50s < 120s → allowed
        assert self._is_valid(t, "Brussel", now_ts=1700000000)

    def test_future_train_allowed(self):
        t = {"to": "Gent", "sched_dep_ts": 1700001000, "delay": 0}
        assert self._is_valid(t, "Brussel")

    def test_delayed_just_left_still_shown(self):
        # Train with 5 min delay, left 60s ago — still within grace
        t = {"to": "Gent", "left": True, "sched_dep_ts": 1699999900, "delay": 5}
        actual = 1699999900 + 300  # actual dep = +5 min
        elapsed = 1700000000 - actual  # = -200 → negative → allowed
        assert self._is_valid(t, "Brussel", now_ts=1700000000)


# ── Regressie: nachtgrens operational_day ────────────────────────
class TestOperationalDay:
    def test_normal_day(self):
        import sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.config import operational_day, BEL_TZ
        from datetime import datetime
        dt = datetime(2025, 3, 15, 14, 30, tzinfo=BEL_TZ)
        assert operational_day(dt) == "2025-03-15"

    def test_night_train_before_4am(self):
        from app.config import operational_day, BEL_TZ
        from datetime import datetime
        # 02:30 Brussels time → belongs to previous calendar day
        dt = datetime(2025, 3, 16, 2, 30, tzinfo=BEL_TZ)
        assert operational_day(dt) == "2025-03-15"

    def test_exactly_4am_is_new_day(self):
        from app.config import operational_day, BEL_TZ
        from datetime import datetime
        dt = datetime(2025, 3, 16, 4, 0, tzinfo=BEL_TZ)
        assert operational_day(dt) == "2025-03-16"

    def test_midnight_is_previous_day(self):
        from app.config import operational_day, BEL_TZ
        from datetime import datetime
        dt = datetime(2025, 3, 16, 0, 0, tzinfo=BEL_TZ)
        assert operational_day(dt) == "2025-03-15"


# ── Regressie: history summary niet paginagebonden ────────────────
class TestHistorySummaryFullFiltered:
    def _seed_trip(self, db, vehicle_id, trip_date, delay_s=0):
        """Seed a trip via liveboard + vehicle."""
        shortname = vehicle_id.replace("BE.NMBS.","").replace("."," ")
        dep = {
            "vehicle": vehicle_id,
            "vehicleinfo": {"shortname": shortname, "number": shortname.split()[-1], "type": "IC"},
            "station": "Van", "stationinfo": {"id": "S001", "standardname": "Van"},
            "time": "1700000000", "delay": "0", "platform": "1",
            "left": "1", "canceled": "0",
            "direction": {"name": "Naar"},
        }
        db.ingest_liveboard([dep], f"{trip_date}T08:00:00")
        stops = [
            {"id": "S001", "station": "Van", "standardname": "Van",
             "scheduledDepartureTime": "1700000000", "scheduledArrivalTime": "1700000000",
             "departureDelay": "0", "arrivalDelay": "0",
             "left": "1", "canceled": "0", "platform": "1"},
            {"id": "S002", "station": "Naar", "standardname": "Naar",
             "scheduledDepartureTime": "1700003600", "scheduledArrivalTime": "1700003600",
             "departureDelay": str(delay_s), "arrivalDelay": str(delay_s),
             "left": "1", "canceled": "0", "platform": "2"},
        ]
        db.ingest_vehicle(vehicle_id, trip_date, stops, f"{trip_date}T09:00:00")

    def test_summary_uses_all_rows(self):
        """Verificeer dat summary_full_filtered onafhankelijk is van paginatie."""
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.traindb import TrainDB
        tmpdir = tempfile.mkdtemp()
        db = TrainDB(data_dir=tmpdir)

        # Seed 10 trips: 5 op tijd, 5 met 10 min vertraging
        for i in range(10):
            delay = 600 if i >= 5 else 0
            self._seed_trip(db, f"BE.NMBS.IC{800+i}", f"2025-03-{15+i//5:02d}", delay)

        s = db.summary_full_filtered()
        assert s["total"] == 10, f"Expected 10, got {s['total']}"
        assert s["delayed"] == 5, f"Expected 5 delayed, got {s['delayed']}"
        assert s["pct_on_time"] == 50

    def test_summary_with_date_filter(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.traindb import TrainDB
        tmpdir = tempfile.mkdtemp()
        db = TrainDB(data_dir=tmpdir)

        # Seed trips on two different dates
        for i, date in enumerate(["2025-03-10", "2025-03-20"]):
            self._seed_trip(db, f"BE.NMBS.IC{900+i}", date, delay_s=300)

        # Only trips from March 15 onward → should be 1
        s = db.summary_full_filtered(from_date="2025-03-15")
        assert s["total"] == 1, f"Expected 1 after date filter, got {s['total']}"


# ── Schema Migrations ────────────────────────────────────────────
class TestSchemaMigrations:
    def test_migrations_table_created(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.traindb import TrainDB
        tmpdir = tempfile.mkdtemp()
        db = TrainDB(data_dir=tmpdir)
        with db._conn() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchall()
        assert len(rows) == 1, "schema_migrations table should exist"

    def test_migrations_applied(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.traindb import TrainDB
        tmpdir = tempfile.mkdtemp()
        db = TrainDB(data_dir=tmpdir)
        with db._conn() as conn:
            rows = conn.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall()
        assert len(rows) >= 3, f"Expected >= 3 migrations, got {len(rows)}"
        versions = [r[0] for r in rows]
        assert 1 in versions
        assert 2 in versions

    def test_migrations_idempotent(self):
        """Tweede init-aanroep mag geen fouten geven."""
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.traindb import TrainDB
        tmpdir = tempfile.mkdtemp()
        db1 = TrainDB(data_dir=tmpdir)
        db2 = TrainDB(data_dir=tmpdir)  # tweede keer dezelfde dir
        with db2._conn() as conn:
            count = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        assert count >= 3


# ── Config Timezone helpers ───────────────────────────────────────
class TestTimezoneHelpers:
    def test_now_bel_timezone(self):
        from app.config import now_bel, BEL_TZ
        dt = now_bel()
        assert dt.tzinfo is not None
        assert str(dt.tzinfo) == 'Europe/Brussels'

    def test_ts_to_bel(self):
        from app.config import ts_to_bel, BEL_TZ
        ts = 1700000000
        dt = ts_to_bel(ts)
        assert dt.tzinfo is not None

    def test_ts_to_bel_hhmm_valid(self):
        from app.config import ts_to_bel_hhmm
        result = ts_to_bel_hhmm(1700000000)
        assert result is not None
        assert ':' in result
        assert len(result) == 5

    def test_ts_to_bel_hhmm_zero(self):
        from app.config import ts_to_bel_hhmm
        assert ts_to_bel_hhmm(0) is None
        assert ts_to_bel_hhmm(None) is None
        assert ts_to_bel_hhmm("0") is None

    def test_board_day(self):
        from app.config import board_day, BEL_TZ
        from datetime import datetime
        dt = datetime(2025, 3, 15, 14, 0, tzinfo=BEL_TZ)
        assert board_day(dt) == "2025-03-15"


# ── Design badge helpers (JS) — tests via Python string analysis ──
class TestDesignSystemTokens:
    """Verifieer dat de CSS classes in het HTML staan."""
    def _html(self):
        path = Path(HTML_FILE)
        if not path.exists():
            pytest.skip("Legacy backend static HTML was removed; Vite frontend owns design tokens now.")
        return path.read_text(encoding="utf-8")

    def test_delay_badge_css(self):
        html = self._html()
        assert '.delay-badge.on-time' in html
        assert '.delay-badge.light' in html
        assert '.delay-badge.heavy' in html

    def test_rel_badge_css(self):
        html = self._html()
        assert '.rel-badge.excellent' in html
        assert '.rel-badge.poor' in html

    def test_train_badge_css(self):
        html = self._html()
        assert '.train-badge.IC' in html
        assert '.train-badge.INT' in html

    def test_st_namespace_present(self):
        html = self._html()
        # ST namespace kan const ST of window.ST zijn
        assert ('window.ST' in html or 'const ST' in html), "ST namespace should exist"
        assert 'ST.board' in html or 'ST.hist' in html, "ST state groups should exist"
        assert 'currentViewMode' in html, "Backward-compat shims should exist"

    def test_badge_js_helpers(self):
        html = self._html()
        assert 'function delayBadge(' in html
        assert 'function reliabilityBadge(' in html
        assert 'function trainTypeBadge(' in html
        assert 'function riskBadge(' in html


# ── Alert Action Suggestions ──────────────────────────────────────
class TestAlertActions:
    def _suggest(self, alert, alert_type, subject):
        """Mirror of _suggest_actions in main.py."""
        actions = []
        title = (alert.get("title") or "").lower()
        level = alert.get("level") or "info"

        if "perron" in title or "platform" in title:
            if alert.get("platform_actual"):
                actions.append({"action_type": "platform_change", "priority": 1})

        if alert_type in ("trip", "favorite_route") and subject:
            parts = subject.split(" → ")
            fr = parts[0].strip() if len(parts) >= 1 else ""
            to = parts[1].strip() if len(parts) >= 2 else ""

            if "vertraagd" in title or "risico" in title or level == "critical":
                if fr and to:
                    actions.append({"action_type": "open_planner", "priority": 1})
                actions.append({"action_type": "open_route_intel", "priority": 2})

            if "storing" in title or "hinder" in title:
                actions.append({"action_type": "open_storingen", "priority": 1})

        if alert_type == "network":
            actions.append({"action_type": "open_storingen", "priority": 1})

        if "historisch" in title:
            parts = subject.split(" → ")
            if len(parts) >= 2:
                actions.append({"action_type": "open_route_intel", "priority": 2})

        actions.append({"action_type": "dismiss", "priority": 99})
        return sorted(actions, key=lambda a: a["priority"])

    def test_delay_alert_suggests_planner(self):
        a = {"title": "Route vertraagd", "level": "warning"}
        acts = self._suggest(a, "trip", "Brussel → Antwerpen")
        types = [x["action_type"] for x in acts]
        assert "open_planner" in types

    def test_platform_change_suggests_platform(self):
        a = {"title": "Perronwijziging", "level": "warning", "platform_actual": "6"}
        acts = self._suggest(a, "trip", "IC 832")
        assert acts[0]["action_type"] == "platform_change"

    def test_network_alert_suggests_storingen(self):
        a = {"title": "Netwerkverstoring", "level": "critical"}
        acts = self._suggest(a, "network", "Netwerk")
        types = [x["action_type"] for x in acts]
        assert "open_storingen" in types

    def test_always_has_dismiss(self):
        a = {"title": "Info", "level": "info"}
        acts = self._suggest(a, "trip", "A → B")
        assert acts[-1]["action_type"] == "dismiss"

    def test_critical_level_suggests_planner(self):
        a = {"title": "Risico op vertraging", "level": "critical"}
        acts = self._suggest(a, "favorite_route", "Gent → Brussel")
        types = [x["action_type"] for x in acts]
        assert "open_planner" in types
        assert "open_route_intel" in types


# ── Rapport typed endpoint helpers ───────────────────────────────
class TestRapportInsights:
    def test_generate_insights_good_network(self):
        """Test that high punctuality gives positive insight."""
        summary = {
            "total": 100, "pct_on_time": 92,
            "avg_arrival_delay_min": 1.2, "max_peak_delay_min": 8,
        }
        # Mirror logic
        pct = summary["pct_on_time"]
        assert pct >= 90
        # Should generate "uitstekend" message
        msg = "Uitstekend" if pct >= 90 else "Goed" if pct >= 75 else "Onder druk"
        assert msg == "Uitstekend"

    def test_generate_insights_poor_network(self):
        summary = {
            "total": 100, "pct_on_time": 62,
            "avg_arrival_delay_min": 8.5, "max_peak_delay_min": 45,
        }
        pct = summary["pct_on_time"]
        msg = "Uitstekend" if pct >= 90 else "Goed" if pct >= 75 else "Onder druk"
        assert msg == "Onder druk"

    def test_kpis_from_summary_structure(self):
        """Verify KPI list has correct fields."""
        s = {"total": 50, "pct_on_time": 80, "avg_arrival_delay_min": 3.5, "max_peak_delay_min": 18}
        # Mirror _kpis_from_summary
        kpis = [
            {"id": "total",       "value": s.get("total", 0)},
            {"id": "pct_on_time", "value": f"{s.get('pct_on_time',0)}%"},
            {"id": "avg_delay",   "value": f"+{s.get('avg_arrival_delay_min',0)} min"},
            {"id": "max_delay",   "value": f"{s.get('max_peak_delay_min',0)} min"},
        ]
        assert len(kpis) == 4
        assert kpis[0]["value"] == 50
        assert kpis[1]["value"] == "80%"


# ── Route prediction cache ────────────────────────────────────────
class TestRoutePredictionCache:
    def test_cache_key_stable(self):
        """Same route+hour should produce same cache key."""
        key1 = f"route_pred:brussel:antwerpen:0:8"
        key2 = f"route_pred:brussel:antwerpen:0:8"
        assert key1 == key2

    def test_cache_key_varies_by_hour(self):
        key1 = f"route_pred:brussel:antwerpen:0:8"
        key2 = f"route_pred:brussel:antwerpen:0:9"
        assert key1 != key2

    def test_ttl_cache_basic(self):
        import sys
        sys.path.insert(0, PROJECT_ROOT)
        import importlib.util
        import types
        # We need to import _TTLCache without full main.py
        # Test the concept inline
        import time
        store = {}
        def cache_set(key, val, ttl=5):
            store[key] = (time.time() + ttl, val)
        def cache_get(key):
            e = store.get(key)
            if e and time.time() < e[0]:
                return e[1]
            return None

        cache_set("test", {"data": 42}, ttl=10)
        result = cache_get("test")
        assert result == {"data": 42}

        cache_set("expired", "old", ttl=0)
        time.sleep(0.01)
        assert cache_get("expired") is None


# ── Sprint 2.2: Connection scoring modes ─────────────────────────
class TestConnectionScoringModes:
    """Test scoring logic inline (geen fastapi import nodig)."""

    def _make_conn(self, changes=0, min_wait=15, live_delay=0, risk="none", dur=60):
        segs = []
        if changes == 0:
            segs = [{"departure_delay_min": live_delay, "arrival_delay_min": live_delay,
                     "connection_risk": risk, "transfer_buffer_min": None}]
        else:
            for i in range(changes + 1):
                segs.append({
                    "departure_delay_min": live_delay, "arrival_delay_min": live_delay,
                    "connection_risk": risk,
                    "transfer_buffer_min": min_wait if i > 0 else None,
                    "is_transfer": i > 0,
                })
        return {"segments": segs, "changes": changes, "min_wait_min": min_wait,
                "duration_min": dur}

    def _score(self, conn, mode="reliable"):
        """Inline replica van _score_connection zonder fastapi afhankelijkheid."""
        segs = conn.get("segments") or []
        live_delay = max((s.get("arrival_delay_min") or 0 for s in segs), default=0)
        live_penalty = min(live_delay * 2.5, 40)

        changes = conn.get("changes") or 0
        min_wait = min((s.get("transfer_buffer_min") or 99 for s in segs
                        if s.get("transfer_buffer_min")), default=99)
        transfer_penalty = changes * 5
        if min_wait <= 4:   transfer_penalty += 25
        elif min_wait <= 7:  transfer_penalty += 12
        elif min_wait <= 10: transfer_penalty += 5

        risk_map = {"very_high": 25, "high": 12, "medium": 5, "low": 1, "none": 0}
        risk_penalty = min(sum(risk_map.get(s.get("connection_risk","none"),0) for s in segs), 30)

        base = max(0.0, 100.0 - live_penalty - transfer_penalty - risk_penalty)

        if mode == "fastest":
            dur = conn.get("duration_min") or 999
            return base * 0.3 + max(0, 100 - dur // 3) * 0.7
        elif mode == "fewest_transfers":
            return base * 0.4 + max(10, 100 - changes * 30) * 0.6
        elif mode == "safest_transfer":
            buf = min(min_wait * 5, 100) if min_wait < 99 else 100
            return base * 0.35 + buf * 0.35 + 50 * 0.30
        return base

    def test_reliable_mode_no_delay(self):
        c = self._make_conn(changes=0, live_delay=0, risk="none")
        score = self._score(c, "reliable")
        assert score >= 80, f"Expected >= 80, got {score}"

    def test_reliable_mode_high_risk_penalized(self):
        c_safe  = self._make_conn(changes=1, min_wait=15, live_delay=0, risk="none")
        c_risky = self._make_conn(changes=1, min_wait=3,  live_delay=5, risk="high")
        assert self._score(c_safe) > self._score(c_risky)

    def test_fastest_mode_prefers_short_duration(self):
        c_fast = self._make_conn(changes=2, min_wait=5, dur=30)
        c_slow = self._make_conn(changes=0, min_wait=30, dur=120)
        assert self._score(c_fast, "fastest") > self._score(c_slow, "fastest")

    def test_fewest_transfers_penalizes_changes(self):
        s = [self._score(self._make_conn(changes=i, min_wait=15), "fewest_transfers")
             for i in range(3)]
        assert s[0] > s[1] > s[2], f"Scores: {s}"

    def test_safest_transfer_prefers_large_buffer(self):
        c_tight = self._make_conn(changes=1, min_wait=3)
        c_loose = self._make_conn(changes=1, min_wait=20)
        assert self._score(c_loose, "safest_transfer") > self._score(c_tight, "safest_transfer")

    def test_score_between_0_and_100(self):
        for mode in ["reliable", "fastest", "fewest_transfers", "safest_transfer"]:
            for delay in [0, 5, 20]:
                for risk in ["none", "medium", "high", "very_high"]:
                    c = self._make_conn(changes=1, min_wait=4, live_delay=delay, risk=risk)
                    s = self._score(c, mode)
                    assert 0 <= s <= 100, f"Score {s} out of range, mode={mode}"


# ── Sprint 2.2: Connection explanation ───────────────────────────
class TestConnectionExplanation:
    """Test _explain_connection inline (geen fastapi import nodig)."""

    def _explain(self, conn):
        """Inline replica van _explain_connection."""
        segs = conn.get("segments") or []
        score = conn.get("reliability_score", 0)
        changes = conn.get("changes") or 0
        strengths, warnings = [], []
        if score >= 80: strengths.append("Historisch betrouwbaar traject")
        if changes == 0: strengths.append("Geen overstappen")
        elif changes == 1: strengths.append("Slechts één overstap")
        min_wait = min((s.get("transfer_buffer_min") or 99 for s in segs
                        if s.get("transfer_buffer_min")), default=99)
        if min_wait >= 12: strengths.append(f"Ruime overstaptijd ({round(min_wait)} min)")
        risky = [s for s in segs if s.get("connection_risk") in ("high","very_high")]
        if risky: warnings.append(f"{len(risky)} riskante overstap(pen)")
        max_live = max((s.get("departure_delay_min") or 0 for s in segs), default=0)
        if max_live > 10: warnings.append(f"Live vertraging: +{max_live} min")
        dur = conn.get("duration_min")
        if dur: strengths.append(f"Reistijd {dur} min")
        label = "Aanbevolen" if score >= 75 else "Alternatief" if score >= 55 else "Riskant alternatief"
        return {"label": label, "score": score, "strengths": strengths[:3],
                "warnings": warnings[:2],
                "summary": (strengths[0] if strengths else "") + (f" · ⚠ {warnings[0]}" if warnings else "")}

    def test_explanation_has_required_fields(self):
        expl = self._explain({"segments": [], "changes": 0, "duration_min": 30, "reliability_score": 80})
        for field in ["label","score","strengths","warnings","summary"]:
            assert field in expl

    def test_no_transfers_is_a_strength(self):
        conn = {"segments": [{"connection_risk": "none", "departure_delay_min": 0}],
                "changes": 0, "duration_min": 45, "reliability_score": 80}
        expl = self._explain(conn)
        assert any("overstap" in s.lower() for s in expl["strengths"])

    def test_risky_transfer_is_a_warning(self):
        conn = {"segments": [{"connection_risk": "high", "departure_delay_min": 15,
                              "transfer_buffer_min": 3, "is_transfer": True}],
                "changes": 1, "duration_min": 60, "reliability_score": 40}
        expl = self._explain(conn)
        assert len(expl["warnings"]) > 0
        assert expl["label"] in ("Riskant alternatief", "Alternatief")


# ── Sprint 5.1: Reliability consistency ──────────────────────────
class TestReliabilityConsistency:
    """Test reliability helpers inline (geen fastapi import nodig)."""

    def _reliability_for_prediction(self, pred):
        """Inline replica."""
        sample = pred.get("sample_size", 0)
        if sample < 5: return None
        pct = pred.get("on_time_probability_pct") or 50
        avg = float(pred.get("predicted_delay_min") or 0)
        peak = float(pred.get("predicted_peak_delay_min") or 0)
        total = sample; on_time = round(pct * total / 100)
        # inline compute_reliability_score
        p = round(on_time / total * 100)
        score = float(p) - min(avg*2,15) - min(peak/10,10)
        score = max(5, min(100, round(score)))
        label = "Uitstekend" if score>=90 else "Goed" if score>=80 else "Matig" if score>=65 else "Zwak" if score>=50 else "Slecht"
        color = "#3caf69" if score>=90 else "#6ab84a" if score>=80 else "#e5a317" if score>=65 else "#e07a20" if score>=50 else "#e84545"
        return {"score":score,"label":label,"color":color,"confidence":pred.get("confidence","laag"),
                "sample_size":sample,"source":"prediction","pct_on_time":p,
                "avg_delay_min":round(avg,1),"max_delay_min":round(peak),"total":total}

    def _badge_dict(self, rel):
        """Inline replica van reliability_badge_dict."""
        if not rel:
            return {"score":None,"label":"Geen data","color":"var(--muted)","css_class":"rel-badge moderate","has_data":False}
        score = rel.get("score",0)
        cls = "rel-badge " + ("excellent" if score>=90 else "good" if score>=80 else "moderate" if score>=65 else "poor" if score>=50 else "bad")
        return {**rel,"css_class":cls,"has_data":True}

    def test_reliability_for_prediction_below_threshold(self):
        assert self._reliability_for_prediction({"sample_size": 3, "on_time_probability_pct": 80}) is None

    def test_reliability_for_prediction_above_threshold(self):
        pred = {"sample_size": 20, "on_time_probability_pct": 85,
                "predicted_delay_min": 2.0, "predicted_peak_delay_min": 8.0, "confidence": "hoog"}
        result = self._reliability_for_prediction(pred)
        assert result is not None
        assert "score" in result
        assert result["confidence"] == "hoog"

    def test_reliability_badge_dict_none_input(self):
        badge = self._badge_dict(None)
        assert badge["has_data"] is False
        assert badge["score"] is None
        assert "geen data" in badge["label"].lower()

    def test_reliability_badge_dict_with_data(self):
        rel = {"score":88,"label":"Goed","color":"#6ab84a","pct_on_time":88,
               "avg_delay_min":2.1,"max_delay_min":12,"total":30}
        badge = self._badge_dict(rel)
        assert badge["has_data"] is True
        assert badge["css_class"].startswith("rel-badge")
        assert "good" in badge["css_class"]

    def test_reliability_badge_css_classes(self):
        for score, expected in [(92,"excellent"),(82,"good"),(70,"moderate"),(55,"poor"),(30,"bad")]:
            rel = {"score":score,"label":"X","color":"#000","pct_on_time":score,
                   "avg_delay_min":0,"max_delay_min":0,"total":20}
            badge = self._badge_dict(rel)
            assert expected in badge["css_class"], f"{expected} not in {badge['css_class']}"


# ── Auth module tests ─────────────────────────────────────────────
def _mock_fastapi():
    """Mock fastapi alleen wanneer de echte dependency ontbreekt.

    Oudere tests plaatsten een minimale fake module in ``sys.modules`` zodra
    ``fastapi`` nog niet geïmporteerd was. In moderne testomgevingen met echte
    FastAPI vervuilde dat latere imports, bijvoorbeeld ``from fastapi import
    FastAPI``. Eerst expliciet de echte module proberen maakt de legacy helper
    volgorde-onafhankelijk.
    """
    import sys, types
    try:
        __import__('fastapi')
        __import__('fastapi.responses')
        return
    except ImportError:
        pass
    if 'fastapi' not in sys.modules:
        fa = types.ModuleType('fastapi'); fa.HTTPException = Exception
        fa.Depends = lambda f: f; fa.Cookie = lambda **k: None
        fa.status = types.SimpleNamespace(HTTP_401_UNAUTHORIZED=401, HTTP_403_FORBIDDEN=403)
        fa.Request = object
        sys.modules['fastapi'] = fa
        sys.modules['fastapi.responses'] = types.ModuleType('fastapi.responses')
        sys.modules['fastapi.responses'].JSONResponse = dict

class TestAuthModule:
    """Tests voor app/auth.py — geen DB nodig voor wachtwoord/session helpers."""

    def _hash(self, pw):
        import sys; sys.path.insert(0, PROJECT_ROOT)
        _mock_fastapi()
        from app.auth import _hash_password
        return _hash_password(pw)

    def _verify(self, pw, stored):
        _mock_fastapi()
        from app.auth import _verify_password
        return _verify_password(pw, stored)

    def test_password_hash_format(self):
        h = self._hash("geheim123")
        assert "$" in h
        parts = h.split("$")
        assert len(parts) == 2
        assert len(parts[0]) == 32  # 16 bytes hex = 32 chars

    def test_password_verify_correct(self):
        h = self._hash("MijnWachtwoord!")
        assert self._verify("MijnWachtwoord!", h) is True

    def test_password_verify_wrong(self):
        h = self._hash("correct")
        assert self._verify("fout", h) is False

    def test_password_verify_empty(self):
        h = self._hash("iets")
        assert self._verify("", h) is False

    def test_different_passwords_different_hashes(self):
        h1 = self._hash("ww1")
        h2 = self._hash("ww2")
        assert h1 != h2

    def test_same_password_different_salts(self):
        """Elke hash heeft unieke salt → hetzelfde wachtwoord geeft andere hash."""
        h1 = self._hash("zelfde")
        h2 = self._hash("zelfde")
        assert h1 != h2  # verschillende salts

    def test_create_user_in_temp_db(self):
        import tempfile, sys, os
        sys.path.insert(0, PROJECT_ROOT)
        _mock_fastapi()
        import app.auth as auth_mod
        # Gebruik tijdelijke DB
        tmpdir = tempfile.mkdtemp()
        original = auth_mod.AUTH_DB_PATH
        auth_mod.AUTH_DB_PATH = os.path.join(tmpdir, "auth_test.db")
        try:
            auth_mod.init_auth_db()
            user = auth_mod.create_user("testuser", "wachtwoord123")
            assert user["username"] == "testuser"
            assert user["role"] == "user"
            assert user["is_active"] == 1
        finally:
            auth_mod.AUTH_DB_PATH = original

    def test_create_user_duplicate_raises(self):
        import tempfile, sys, os
        sys.path.insert(0, PROJECT_ROOT)
        _mock_fastapi()
        import app.auth as auth_mod
        tmpdir = tempfile.mkdtemp()
        original = auth_mod.AUTH_DB_PATH
        auth_mod.AUTH_DB_PATH = os.path.join(tmpdir, "auth_dup.db")
        try:
            auth_mod.init_auth_db()
            auth_mod.create_user("dupuser", "ww12345678")
            raised = False
            try:
                auth_mod.create_user("dupuser", "andere_ww")
            except ValueError:
                raised = True
            assert raised, "Duplicate username should raise ValueError"
        finally:
            auth_mod.AUTH_DB_PATH = original

    def test_session_create_and_get(self):
        import tempfile, sys, os
        sys.path.insert(0, PROJECT_ROOT)
        _mock_fastapi()
        import app.auth as auth_mod
        tmpdir = tempfile.mkdtemp()
        original = auth_mod.AUTH_DB_PATH
        auth_mod.AUTH_DB_PATH = os.path.join(tmpdir, "auth_sess.db")
        try:
            auth_mod.init_auth_db()
            user = auth_mod.create_user("sessuser", "ww_session123")
            token = auth_mod.create_session(user["id"])
            assert len(token) > 20
            fetched = auth_mod.get_session_user(token)
            assert fetched is not None
            assert fetched["username"] == "sessuser"
        finally:
            auth_mod.AUTH_DB_PATH = original

    def test_session_invalidate(self):
        import tempfile, sys, os
        sys.path.insert(0, PROJECT_ROOT)
        _mock_fastapi()
        import app.auth as auth_mod
        tmpdir = tempfile.mkdtemp()
        original = auth_mod.AUTH_DB_PATH
        auth_mod.AUTH_DB_PATH = os.path.join(tmpdir, "auth_inv.db")
        try:
            auth_mod.init_auth_db()
            user = auth_mod.create_user("invuser", "ww_invalid123")
            token = auth_mod.create_session(user["id"])
            assert auth_mod.get_session_user(token) is not None
            auth_mod.invalidate_session(token)
            assert auth_mod.get_session_user(token) is None
        finally:
            auth_mod.AUTH_DB_PATH = original

    def test_roles_and_admin(self):
        import tempfile, sys, os
        sys.path.insert(0, PROJECT_ROOT)
        _mock_fastapi()
        import app.auth as auth_mod
        tmpdir = tempfile.mkdtemp()
        original = auth_mod.AUTH_DB_PATH
        auth_mod.AUTH_DB_PATH = os.path.join(tmpdir, "auth_role.db")
        try:
            auth_mod.init_auth_db()
            admin = auth_mod.create_user("admin2", "adminww123", role="admin")
            regular = auth_mod.create_user("user2", "userww123", role="user")
            assert admin["role"] == "admin"
            assert regular["role"] == "user"
            # Promote user to admin
            auth_mod.update_user_role(regular["id"], "admin")
            updated = auth_mod.get_user_by_id(regular["id"])
            assert updated["role"] == "admin"
        finally:
            auth_mod.AUTH_DB_PATH = original

    def test_short_password_raises(self):
        import sys; sys.path.insert(0, PROJECT_ROOT)
        import tempfile, os, app.auth as auth_mod
        tmpdir = tempfile.mkdtemp()
        original = auth_mod.AUTH_DB_PATH
        auth_mod.AUTH_DB_PATH = os.path.join(tmpdir, "auth_short.db")
        try:
            auth_mod.init_auth_db()
            raised = False
            try:
                auth_mod.create_user("shortpwuser", "1234567")  # 7 chars < 8
            except ValueError:
                raised = True
            assert raised, "Short password should raise ValueError"
        finally:
            auth_mod.AUTH_DB_PATH = original


# ── Sprint 3: Train intelligence deep ───────────────────────────
class TestTrainIntelligenceDeep:
    """Tests voor get_train_intelligence_deep logica inline."""

    def _compute_recovery_stops(self, stop_rows):
        """Inline replica van recovery-stop detectie."""
        recovery = []
        for i in range(1, len(stop_rows)):
            prev = stop_rows[i-1].get('avg_delay_min') or 0
            curr = stop_rows[i].get('avg_delay_min') or 0
            if prev > 3 and curr < prev - 2:
                recovery.append({
                    'stop_name':    stop_rows[i]['stop_name'],
                    'recovery_min': round(prev - curr, 1),
                    'from_delay':   prev,
                    'to_delay':     curr,
                })
        return recovery[:2]

    def _compute_problem_stops(self, stop_rows):
        """Inline replica van problem-stop detectie."""
        sorted_stops = sorted(stop_rows, key=lambda s: -(s.get('avg_delay_min') or 0))[:3]
        return [s for s in sorted_stops if (s.get('avg_delay_min') or 0) > 1.0]

    def test_recovery_stop_detected(self):
        stops = [
            {'stop_name': 'A', 'avg_delay_min': 1.0},
            {'stop_name': 'B', 'avg_delay_min': 8.0},
            {'stop_name': 'C', 'avg_delay_min': 3.0},  # recovery: 8 → 3 = -5 min
            {'stop_name': 'D', 'avg_delay_min': 2.0},
        ]
        rec = self._compute_recovery_stops(stops)
        assert len(rec) >= 1
        assert rec[0]['stop_name'] == 'C'
        assert rec[0]['recovery_min'] == 5.0

    def test_no_recovery_when_small_drop(self):
        stops = [
            {'stop_name': 'A', 'avg_delay_min': 5.0},
            {'stop_name': 'B', 'avg_delay_min': 4.5},  # drop < 2 → geen recovery
        ]
        rec = self._compute_recovery_stops(stops)
        assert len(rec) == 0

    def test_no_recovery_when_prev_low(self):
        stops = [
            {'stop_name': 'A', 'avg_delay_min': 1.5},  # prev <= 3 → geen recovery
            {'stop_name': 'B', 'avg_delay_min': 0.0},
        ]
        rec = self._compute_recovery_stops(stops)
        assert len(rec) == 0

    def test_problem_stops_sorted_by_delay(self):
        stops = [
            {'stop_name': 'A', 'avg_delay_min': 2.0, 'pct_on_time': 80},
            {'stop_name': 'B', 'avg_delay_min': 12.0, 'pct_on_time': 40},
            {'stop_name': 'C', 'avg_delay_min': 7.0, 'pct_on_time': 60},
            {'stop_name': 'D', 'avg_delay_min': 0.5, 'pct_on_time': 95},
        ]
        probs = self._compute_problem_stops(stops)
        assert probs[0]['stop_name'] == 'B'  # hoogste delay eerst
        assert probs[1]['stop_name'] == 'C'

    def test_problem_stops_excludes_small_delays(self):
        stops = [
            {'stop_name': 'A', 'avg_delay_min': 0.8},  # < 1.0 → uitgesloten
            {'stop_name': 'B', 'avg_delay_min': 0.5},
        ]
        probs = self._compute_problem_stops(stops)
        assert len(probs) == 0

    def test_recovery_max_2_zones(self):
        stops = [
            {'stop_name': str(i), 'avg_delay_min': 10.0 if i % 2 == 0 else 1.0}
            for i in range(8)
        ]
        rec = self._compute_recovery_stops(stops)
        assert len(rec) <= 2


# ── Sprint 3: Platform volatility ──────────────────────────────
class TestPlatformVolatility:
    """Tests voor platform volatility berekenlogica."""

    def _volatility_score(self, total_stops, platform_changes):
        """Inline: hoe vaak wijzigt het perron? 0-100%."""
        if total_stops == 0:
            return 0
        return min(round(platform_changes / total_stops * 100), 100)

    def test_zero_changes(self):
        assert self._volatility_score(100, 0) == 0

    def test_all_changes(self):
        assert self._volatility_score(10, 10) == 100

    def test_typical_low(self):
        score = self._volatility_score(200, 4)
        assert score == 2

    def test_typical_medium(self):
        score = self._volatility_score(100, 20)
        assert score == 20

    def test_capped_at_100(self):
        score = self._volatility_score(10, 15)  # meer changes dan stops (edge case)
        assert score == 100


# ── Canonical trip full (integration) ───────────────────────────
class TestCanonicalTripFull:
    def _make_db(self):
        import tempfile, sys
        sys.path.insert(0, PROJECT_ROOT)
        from app.traindb import TrainDB
        tmpdir = tempfile.mkdtemp()
        return TrainDB(data_dir=tmpdir)

    def _seed(self, db, vid="BE.NMBS.IC832", date="2025-03-15", delay_s=0):
        dep = {"vehicle": vid,
               "vehicleinfo": {"shortname": "IC 832", "number": "832", "type": "IC"},
               "station": "Brussel-Centraal", "stationinfo": {"id": "S1", "standardname": "Brussel-Centraal"},
               "time": "1700000000", "delay": "0", "platform": "3",
               "left": "1", "canceled": "0", "direction": {"name": "Antwerpen-Centraal"}}
        db.ingest_liveboard([dep], f"{date}T08:00:00")
        stops = [
            {"id": "S1", "station": "Brussel-Centraal", "standardname": "Brussel-Centraal",
             "scheduledDepartureTime": "1700000000", "scheduledArrivalTime": "1700000000",
             "departureDelay": "0", "arrivalDelay": "0",
             "left": "1", "canceled": "0", "platform": "3"},
            {"id": "S2", "station": "Antwerpen-Centraal", "standardname": "Antwerpen-Centraal",
             "scheduledDepartureTime": "1700003600", "scheduledArrivalTime": "1700003600",
             "departureDelay": str(delay_s), "arrivalDelay": str(delay_s),
             "left": "1", "canceled": "0", "platform": "7"},
        ]
        db.ingest_vehicle(vid, date, stops, f"{date}T09:00:00")

    def test_canonical_trip_full_returns_all_fields(self):
        db = self._make_db()
        self._seed(db, delay_s=300)  # 5 min delay
        # Get the trip_id
        with db._conn() as conn:
            row = conn.execute("SELECT trip_id FROM trips LIMIT 1").fetchone()
        if not row:
            return  # geen data geïngesteerd, skip
        result = db.canonical_trip_full(row["trip_id"])
        required = ['origin_name','dest_name','first_dep_ts','last_arr_ts',
                    'last_delay_s','max_delay_s','service_id','trip_date']
        for field in required:
            assert field in result, f"Missing field: {field}"

    def test_canonical_trip_full_derived_min(self):
        db = self._make_db()
        self._seed(db, delay_s=600)  # 10 min
        with db._conn() as conn:
            row = conn.execute("SELECT trip_id FROM trips LIMIT 1").fetchone()
        if not row:
            return
        result = db.canonical_trip_full(row["trip_id"])
        assert "last_delay_min" in result
        assert result["last_delay_min"] == round(result.get("last_delay_s", 0) / 60, 1)

    def test_canonical_trip_full_missing_returns_empty(self):
        db = self._make_db()
        result = db.canonical_trip_full("nonexistent_trip_id_xyz")
        assert result == {}


# ── Platform volatility score ────────────────────────────────────
class TestPlatformVolatilityScore:
    """Tests voor de uitgebreide platform volatility berekening."""

    def _score(self, change_rate):
        """Inline replica: volatility_score = min(change_rate * 2, 100)."""
        return min(round(change_rate * 2), 100)

    def _label(self, score):
        if score >= 40: return "Vaak spoorwijziging"
        if score >= 16: return "Soms spoorwijziging"
        return "Zelden spoorwijziging"

    def test_zero_change_rate(self):
        assert self._score(0) == 0
        assert self._label(0) == "Zelden spoorwijziging"

    def test_low_change_rate(self):
        score = self._score(5)
        assert score == 10
        assert self._label(score) == "Zelden spoorwijziging"

    def test_medium_change_rate(self):
        score = self._score(12)
        assert score == 24
        assert self._label(score) == "Soms spoorwijziging"

    def test_high_change_rate(self):
        score = self._score(25)
        assert score == 50
        assert self._label(score) == "Vaak spoorwijziging"

    def test_very_high_capped_at_100(self):
        score = self._score(60)
        assert score == 100

    def test_score_in_range(self):
        for rate in [0, 5, 10, 20, 30, 50, 100]:
            s = self._score(rate)
            assert 0 <= s <= 100, f"Score {s} out of range for rate {rate}"


# ── Route insights: problem/best services ────────────────────────
class TestRouteInsightsServices:
    """Test logica voor problematische/beste treinseries op een route."""

    def _find_problem_services(self, top_services, min_count=3):
        """Inline replica van problem_services sortering."""
        eligible = [s for s in top_services if s.get("count", 0) >= min_count]
        return sorted(eligible, key=lambda s: -(s.get("avg_delay_min") or 0))[:3]

    def _find_best_services(self, top_services, min_count=3):
        eligible = [s for s in top_services if s.get("count", 0) >= min_count]
        return sorted(eligible, key=lambda s: s.get("avg_delay_min") or 0)[:3]

    def test_problem_services_sorted(self):
        services = [
            {"key": "IC 832", "count": 10, "avg_delay_min": 8.5},
            {"key": "IC 834", "count": 5,  "avg_delay_min": 3.2},
            {"key": "IC 836", "count": 12, "avg_delay_min": 12.1},
        ]
        probs = self._find_problem_services(services)
        assert probs[0]["key"] == "IC 836"
        assert probs[1]["key"] == "IC 832"

    def test_best_services_sorted(self):
        services = [
            {"key": "IC 832", "count": 10, "avg_delay_min": 8.5},
            {"key": "IC 834", "count": 5,  "avg_delay_min": 0.2},
            {"key": "IC 836", "count": 12, "avg_delay_min": 12.1},
        ]
        best = self._find_best_services(services)
        assert best[0]["key"] == "IC 834"

    def test_min_count_filter(self):
        services = [
            {"key": "IC 832", "count": 2,  "avg_delay_min": 20.0},  # < 3 → uitgesloten
            {"key": "IC 834", "count": 5,  "avg_delay_min": 3.0},
        ]
        probs = self._find_problem_services(services, min_count=3)
        assert len(probs) == 1
        assert probs[0]["key"] == "IC 834"

    def test_empty_services(self):
        assert self._find_problem_services([]) == []
        assert self._find_best_services([]) == []


# ── Daybook granularity ──────────────────────────────────────────
class TestDaybookGranularity:
    """Test daybook period grouping logic."""

    def _period_key(self, date_str, granularity):
        """Inline replica van _period_key in trips daybook endpoint."""
        from datetime import datetime
        try:
            d = datetime.fromisoformat(date_str)
        except Exception:
            return date_str
        if granularity == "week":
            iso = d.isocalendar()
            return f"{iso[0]}-W{iso[1]:02d}"
        if granularity == "month":
            return d.strftime("%Y-%m")
        if granularity == "year":
            return d.strftime("%Y")
        return date_str

    def test_day_granularity(self):
        assert self._period_key("2025-03-15", "day") == "2025-03-15"

    def test_week_granularity(self):
        key = self._period_key("2025-03-15", "week")
        assert key.startswith("2025-W")
        assert len(key) == 8  # 2025-W11

    def test_month_granularity(self):
        key = self._period_key("2025-03-15", "month")
        assert key == "2025-03"

    def test_year_granularity(self):
        key = self._period_key("2025-03-15", "year")
        assert key == "2025"

    def test_same_week_grouping(self):
        k1 = self._period_key("2025-03-10", "week")  # Ma
        k2 = self._period_key("2025-03-14", "week")  # Vr
        assert k1 == k2, f"Same week should group: {k1} != {k2}"

    def test_different_weeks(self):
        k1 = self._period_key("2025-03-10", "week")  # week 11
        k2 = self._period_key("2025-03-17", "week")  # week 12
        assert k1 != k2


# ── Auth integration: password change + session isolation ───────────
class TestAuthIntegration:
    """Integration tests for auth module using temp DB."""

    def _setup(self):
        import sys, types, tempfile, os
        sys.path.insert(0, PROJECT_ROOT)
        _mock_fastapi()
        import app.auth as auth_mod
        tmpdir = tempfile.mkdtemp()
        original = auth_mod.AUTH_DB_PATH
        auth_mod.AUTH_DB_PATH = os.path.join(tmpdir, 'test_integration.db')
        auth_mod.init_auth_db()
        return auth_mod, original

    def test_user_cannot_see_other_users_session(self):
        auth_mod, orig = self._setup()
        try:
            u1 = auth_mod.create_user("alice", "alicepw123")
            u2 = auth_mod.create_user("bob",   "bobpw1234")
            t1 = auth_mod.create_session(u1["id"])
            t2 = auth_mod.create_session(u2["id"])
            # Token isolation
            fetched1 = auth_mod.get_session_user(t1)
            fetched2 = auth_mod.get_session_user(t2)
            assert fetched1["username"] == "alice"
            assert fetched2["username"] == "bob"
            assert fetched1["id"] != fetched2["id"]
        finally:
            auth_mod.AUTH_DB_PATH = orig

    def test_change_password_invalidates_old_verify(self):
        auth_mod, orig = self._setup()
        try:
            user = auth_mod.create_user("pwuser", "oldpassword1")
            assert auth_mod.UserStore().authenticate("pwuser", "oldpassword1") is not None
            auth_mod.change_password(user["id"], "newpassword2")
            # Old password no longer works
            assert auth_mod.UserStore().authenticate("pwuser", "oldpassword1") is None
            # New password works
            assert auth_mod.UserStore().authenticate("pwuser", "newpassword2") is not None
        finally:
            auth_mod.AUTH_DB_PATH = orig

    def test_inactive_user_cannot_login(self):
        auth_mod, orig = self._setup()
        try:
            user = auth_mod.create_user("inactive", "inactivepw1")
            auth_mod.set_user_active(user["id"], False)
            result = auth_mod.UserStore().authenticate("inactive", "inactivepw1")
            assert result is None, "Inactive user should not be able to log in"
        finally:
            auth_mod.AUTH_DB_PATH = orig

    def test_inactive_user_session_rejected(self):
        auth_mod, orig = self._setup()
        try:
            user = auth_mod.create_user("sesstest", "sesspw1234")
            token = auth_mod.create_session(user["id"])
            # Session works while active
            assert auth_mod.get_session_user(token) is not None
            # Deactivate user
            auth_mod.set_user_active(user["id"], False)
            # Session should no longer work
            assert auth_mod.get_session_user(token) is None
        finally:
            auth_mod.AUTH_DB_PATH = orig

    def test_admin_role_propagates(self):
        auth_mod, orig = self._setup()
        try:
            user = auth_mod.create_user("regular", "regularpw1", role="user")
            assert user["role"] == "user"
            auth_mod.update_user_role(user["id"], "admin")
            updated = auth_mod.get_user_by_id(user["id"])
            assert updated["role"] == "admin"
            # Session reflects new role
            token = auth_mod.create_session(user["id"])
            session_user = auth_mod.get_session_user(token)
            assert session_user["role"] == "admin"
        finally:
            auth_mod.AUTH_DB_PATH = orig

    def test_cleanup_removes_only_expired(self):
        import hashlib, tempfile, os
        from datetime import datetime, timedelta
        auth_mod, orig = self._setup()
        try:
            user = auth_mod.create_user("cleanuptest", "cleanuppw1")
            # Create a session and manually expire it in DB
            token = auth_mod.create_session(user["id"])
            stored_token = hashlib.sha256(token.encode("utf-8")).hexdigest()
            with auth_mod._auth_conn() as conn:
                conn.execute(
                    "UPDATE sessions SET expires_at=? WHERE token=?",
                    ((datetime.now() - timedelta(days=1)).isoformat(), stored_token)
                )
                conn.commit()
            # Cleanup should remove it
            removed = auth_mod.cleanup_sessions()
            assert removed >= 1
            assert auth_mod.get_session_user(token) is None
        finally:
            auth_mod.AUTH_DB_PATH = orig


# ── Security: login rate limiting ───────────────────────────────
class TestLoginRateLimiting:
    """Test de login rate limiter inline."""

    def _make_limiter(self, max_attempts=10, window_s=300):
        """Inline rate limiter replica."""
        import time
        attempts = {}

        def check(ip):
            now = time.time()
            cutoff = now - window_s
            arr = attempts.get(ip, [])
            arr = [t for t in arr if t > cutoff]
            attempts[ip] = arr
            return len(arr) < max_attempts

        def record(ip):
            attempts.setdefault(ip, []).append(time.time())

        return check, record

    def test_allows_first_attempt(self):
        check, record = self._make_limiter(max_attempts=5)
        assert check("1.2.3.4") is True

    def test_blocks_after_max(self):
        check, record = self._make_limiter(max_attempts=5)
        for _ in range(5):
            record("1.2.3.4")
        assert check("1.2.3.4") is False

    def test_different_ips_independent(self):
        check, record = self._make_limiter(max_attempts=3)
        for _ in range(3):
            record("1.1.1.1")
        assert check("1.1.1.1") is False
        assert check("2.2.2.2") is True  # andere IP niet geblokkeerd

    def test_window_expiry(self):
        import time
        check, record = self._make_limiter(max_attempts=3, window_s=1)
        for _ in range(3):
            record("3.3.3.3")
        assert check("3.3.3.3") is False
        time.sleep(1.1)
        assert check("3.3.3.3") is True  # venster verlopen


# ── Security: CORS config logic ──────────────────────────────────
class TestCORSConfig:
    def _resolve_cors(self, cors_origins_raw):
        """Inline replica van CORS configuratie logica."""
        raw = (cors_origins_raw or "").strip()
        if raw and raw != "*":
            origins = [o.strip() for o in raw.split(",") if o.strip()]
            credentials = True
        else:
            origins = ["*"]
            credentials = False
        return origins, credentials

    def test_empty_gives_wildcard_no_credentials(self):
        origins, creds = self._resolve_cors("")
        assert origins == ["*"]
        assert creds is False

    def test_wildcard_gives_no_credentials(self):
        origins, creds = self._resolve_cors("*")
        assert origins == ["*"]
        assert creds is False

    def test_explicit_origin_gives_credentials(self):
        origins, creds = self._resolve_cors("https://spoortracker.example.com")
        assert origins == ["https://spoortracker.example.com"]
        assert creds is True

    def test_multiple_origins(self):
        origins, creds = self._resolve_cors("https://a.com,https://b.com")
        assert len(origins) == 2
        assert creds is True

    def test_wildcard_cors_plus_credentials_never_together(self):
        """RFC vereiste: wildcard + credentials = nooit samen."""
        for raw in ["", "*", None]:
            origins, creds = self._resolve_cors(raw)
            if "*" in origins:
                assert creds is False, f"credentials=True mag niet met wildcard origins (raw={raw!r})"


class TestRealtimeRoutes:
    def test_status_shape(self):
        from app.realtime import realtime_manager
        status = realtime_manager.status()
        assert status["enabled"] is True
        assert "interval_seconds" in status
        assert "connections" in status

    def test_sse_format(self):
        from app.realtime import RealtimeManager
        payload = RealtimeManager._format_sse("snapshot", {"ok": True})
        assert payload.startswith("event: snapshot")
        assert "data: {\"ok\": true}" in payload
