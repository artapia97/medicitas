"""RF-01: administrator login.

Key rule from the user's spec: the error message MUST be identical for
unknown user and wrong password, so the response does not reveal which
of the two failed.
"""
from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# Successful login
# ---------------------------------------------------------------------------
def test_login_with_correct_credentials_returns_token(client, admin_credentials):
    r = client.post("/api/auth/login", json=admin_credentials)
    assert r.status_code == 200, r.text

    body = r.json()
    assert set(body.keys()) == {"access_token", "token_type", "expires_in"}
    assert body["token_type"] == "bearer"
    # JWT_EXPIRATION_MINUTES = 60 in tests/conftest.py → 3600 seconds.
    assert body["expires_in"] == 3600
    # A JWT always has three dot-separated segments.
    assert body["access_token"].count(".") == 2


def test_login_token_grants_access_to_admin_endpoints(client, admin_credentials):
    r = client.post("/api/auth/login", json=admin_credentials)
    token = r.json()["access_token"]
    r2 = client.get("/api/doctors", headers={"Authorization": f"Bearer {token}"})
    assert r2.status_code == 200


def test_login_response_does_not_leak_password_fields(client, admin_credentials):
    r = client.post("/api/auth/login", json=admin_credentials)
    body = r.json()
    assert "password" not in body
    assert "password_hash" not in body


# ---------------------------------------------------------------------------
# Failed login: 401 with WWW-Authenticate: Bearer
# ---------------------------------------------------------------------------
def test_login_with_wrong_password_returns_401(client):
    r = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "definitely-wrong"},
    )
    assert r.status_code == 401
    assert "detail" in r.json()
    assert r.headers.get("WWW-Authenticate") == "Bearer"


def test_login_with_unknown_user_returns_401(client):
    r = client.post(
        "/api/auth/login",
        json={"username": "ghost", "password": "whatever"},
    )
    assert r.status_code == 401
    assert "detail" in r.json()


def test_login_same_message_for_unknown_user_and_wrong_password(client):
    """Do not reveal which factor failed (RF-01 + user's addendum to P3)."""
    r_user = client.post(
        "/api/auth/login",
        json={"username": "ghost", "password": "test-password-123"},
    )
    r_pass = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "definitely-wrong"},
    )
    assert r_user.status_code == 401
    assert r_pass.status_code == 401
    assert r_user.json()["detail"] == r_pass.json()["detail"]


# ---------------------------------------------------------------------------
# Invalid payloads are 422, never 401
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "payload",
    [
        {},                                       # both missing
        {"username": "", "password": "x"},        # empty username
        {"username": "admin", "password": ""},    # empty password
        {"username": "admin"},                    # missing password
        {"password": "admin"},                    # missing username
    ],
)
def test_login_invalid_payload_returns_422(client, payload):
    r = client.post("/api/auth/login", json=payload)
    assert r.status_code == 422, r.text


def test_login_password_over_72_bytes_returns_422(client):
    """bcrypt only considers the first 72 bytes; the schema rejects longer."""
    too_long = "a" * 73
    r = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": too_long},
    )
    assert r.status_code == 422