from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app import auth


def authenticate_test_client(client: TestClient, *, role: str = "user") -> dict:
    """Create a unique real auth user and attach a server-side session cookie."""
    suffix = uuid.uuid4().hex[:12]
    user = auth.create_user(
        f"test-{role}-{suffix}",
        f"Strong-{suffix}-Pass9",
        role=role,
    )
    token = auth.create_session(user["id"])
    client.cookies.set(auth.SESSION_COOKIE, token)
    return user
