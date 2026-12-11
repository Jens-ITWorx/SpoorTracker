from __future__ import annotations

import pytest

from app import auth as auth_mod
from app import personal_db
from app.services import personal_service
from app.services.mail_import_service import import_mail_trip, resolve_mail_import_user


@pytest.fixture
def isolated_mail_import_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_mod, "AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setattr(personal_db, "DB_PATH", tmp_path / "profile.db")
    monkeypatch.delenv("MAIL_IMPORT_USER_ID", raising=False)
    monkeypatch.delenv("USER_EMAIL", raising=False)
    auth_mod.init_auth_db()
    personal_db.init_personal_db()


def _create_user(username: str, *, email: str | None = None) -> dict:
    return auth_mod.create_user(
        username,
        f"{username}Pass123",
        role="user",
        email=email,
    )


def test_mail_import_explicit_user_id_selects_only_that_active_owner(
    isolated_mail_import_storage,
    monkeypatch,
):
    mailbox_owner = _create_user("mailbox-owner", email="mailbox@example.test")
    explicit_owner = _create_user("explicit-owner", email="explicit@example.test")
    monkeypatch.setenv("USER_EMAIL", mailbox_owner["email"])
    monkeypatch.setenv("MAIL_IMPORT_USER_ID", str(explicit_owner["id"]))

    resolved = resolve_mail_import_user()

    assert resolved is not None
    assert resolved["id"] == explicit_owner["id"]

    auth_mod.set_user_active(explicit_owner["id"], False)
    assert resolve_mail_import_user() is None


def test_mail_import_user_email_requires_one_exact_active_match(
    isolated_mail_import_storage,
    monkeypatch,
):
    _create_user("other-user", email="other@example.test")
    expected_owner = _create_user("matched-user", email="matched@example.test")
    monkeypatch.setenv("USER_EMAIL", "  MATCHED@example.test  ")

    resolved = resolve_mail_import_user()

    assert resolved is not None
    assert resolved["id"] == expected_owner["id"]


def test_mail_import_uses_the_only_active_user_as_single_user_fallback(
    isolated_mail_import_storage,
    monkeypatch,
):
    active_owner = _create_user("single-active")
    inactive_user = _create_user("inactive-user", email="inactive@example.test")
    auth_mod.set_user_active(inactive_user["id"], False)
    monkeypatch.setenv("USER_EMAIL", "unmatched@example.test")

    resolved = resolve_mail_import_user()

    assert resolved is not None
    assert resolved["id"] == active_owner["id"]


@pytest.mark.parametrize("mailbox", (None, "unmatched@example.test"))
def test_mail_import_ambiguous_multi_user_configuration_fails_closed(
    isolated_mail_import_storage,
    monkeypatch,
    mailbox,
):
    _create_user("first-user", email="first@example.test")
    _create_user("second-user", email="second@example.test")
    if mailbox is None:
        monkeypatch.delenv("USER_EMAIL", raising=False)
    else:
        monkeypatch.setenv("USER_EMAIL", mailbox)

    assert resolve_mail_import_user() is None


def test_mail_import_writes_canonical_trip_only_to_the_resolved_user_scope(
    isolated_mail_import_storage,
    monkeypatch,
):
    owner = _create_user("trip-owner", email="owner@example.test")
    other_user = _create_user("other-trip-user", email="other-trip@example.test")
    monkeypatch.setenv("MAIL_IMPORT_USER_ID", str(owner["id"]))
    resolved = resolve_mail_import_user("other-trip@example.test")
    assert resolved is not None

    created = import_mail_trip(
        resolved["id"],
        {
            "from_station": "Gent-Sint-Pieters",
            "to_station": "Brussel-Zuid",
            "departure_date": "2026-08-30",
            "departure_time": "08:12",
            "actual_departure": "08:18",
            "train_id": "BE.NMBS.IC500",
            "train_type": "IC",
            "platform": "7",
            "delay_minutes": 6,
            "status": "completed",
            "received_at": "2026-08-30T07:50:00+02:00",
            "booking_ref": "ownership-regression",
        },
    )

    owner_trips = personal_service.list_user_trips(str(owner["id"]), limit=10)
    other_trips = personal_service.list_user_trips(str(other_user["id"]), limit=10)

    assert created["user_id"] == str(owner["id"])
    assert created["origin_name"] == "Gent-Sint-Pieters"
    assert created["destination_name"] == "Brussel-Zuid"
    assert created["source"] == "email"
    assert created["status"] == "completed"
    assert created["planner_context"] == {
        "mail_received_at": "2026-08-30T07:50:00+02:00",
        "booking_ref": "ownership-regression",
        "import_source": "nmbs_mail",
    }
    assert owner_trips["meta"]["count"] == 1
    assert owner_trips["data"][0]["trip_id"] == created["trip_id"]
    assert other_trips["meta"]["count"] == 0
