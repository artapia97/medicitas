"""RNF-02: every admin endpoint requires a valid JWT.

Login and the public schedule are the only routes without authentication;
they are covered in test_auth.py and (for RF-10) in test_public_schedule.py.
"""
from __future__ import annotations

import jwt
import pytest

from app.config import settings
from app.security import ALGORITHM


# ---------------------------------------------------------------------------
# Every admin endpoint rejects unauthenticated requests with 401
# ---------------------------------------------------------------------------
ADMIN_READ_PATHS = [
    "/api/specialties",
    "/api/doctors",
    "/api/patients",
    "/api/appointments",
]

ADMIN_WRITE_REQUESTS = [
    ("post", "/api/specialties", {"name": "X", "description": None}),
    ("put", "/api/specialties/1", {"name": "X", "description": None}),
    (
        "post",
        "/api/doctors",
        {
            "first_name": "A", "last_name": "B", "license_number": "L-1",
            "phone": None, "email": None, "specialty_id": 1,
        },
    ),
    (
        "put",
        "/api/doctors/1",
        {
            "first_name": "A", "last_name": "B", "license_number": "L-1",
            "phone": None, "email": None, "specialty_id": 1, "is_active": True,
        },
    ),
    (
        "post",
        "/api/patients",
        {
            "national_id": "1", "first_name": "A", "last_name": "B",
            "birth_date": None, "phone": "1", "email": None,
        },
    ),
    (
        "put",
        "/api/patients/1",
        {
            "national_id": "1", "first_name": "A", "last_name": "B",
            "birth_date": None, "phone": "1", "email": None, "is_active": True,
        },
    ),
    (
        "post",
        "/api/appointments",
        {
            "patient_id": 1, "doctor_id": 1,
            "date": "2030-01-08", "start_time": "08:00", "reason": "X",
        },
    ),
    ("patch", "/api/appointments/1", {"status": "CANCELLED"}),
]


@pytest.mark.parametrize("path", ADMIN_READ_PATHS)
def test_admin_read_endpoints_require_auth(client, path):
    r = client.get(path)
    assert r.status_code == 401, r.text
    assert r.headers.get("WWW-Authenticate") == "Bearer"


def test_admin_availability_requires_auth(client):
    r = client.get("/api/doctors/1/availability", params={"date": "2026-01-08"})
    assert r.status_code == 401
    assert r.headers.get("WWW-Authenticate") == "Bearer"


@pytest.mark.parametrize("method,path,payload", ADMIN_WRITE_REQUESTS)
def test_admin_write_endpoints_require_auth(client, method, path, payload):
    r = getattr(client, method)(path, json=payload)
    assert r.status_code == 401, r.text
    assert r.headers.get("WWW-Authenticate") == "Bearer"


# ---------------------------------------------------------------------------
# Malformed headers. The detail is the app's own message (produced by
# `get_current_admin_id`), not a generic "Not authenticated". Verifying
# the exact text pins the app's behavior and closes the mutation
# `HTTPBearer(auto_error=False) -> True`, which would otherwise be
# indistinguishable from the client when FastAPI returns 401 for both paths.
# ---------------------------------------------------------------------------
def test_missing_authorization_header_returns_401(client):
    r = client.get("/api/doctors")
    assert r.status_code == 401
    assert r.json()["detail"] == "Token de autenticación ausente."


@pytest.mark.parametrize("header_value", [
    "NotBearer abc",   # scheme lexicographically > "bearer"
    "Basic abc",       # scheme lexicographically < "bearer"
    "Bearer ",         # empty token
    "Bearer",          # no token at all
])
def test_wrong_scheme_or_missing_token_returns_401(client, header_value):
    r = client.get("/api/doctors", headers={"Authorization": header_value})
    assert r.status_code == 401
    assert r.json()["detail"] == "Token de autenticación ausente."


# ---------------------------------------------------------------------------
# Tampered or invalid tokens
# ---------------------------------------------------------------------------
def test_token_with_wrong_signature_returns_401(client, admin_token):
    # Re-sign the same payload with a different key: signature is invalid.
    payload = jwt.decode(admin_token, options={"verify_signature": False})
    forged = jwt.encode(payload, "wrong-secret", algorithm=ALGORITHM)
    r = client.get("/api/doctors", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_token_with_wrong_algorithm_returns_401(client, admin_token):
    """The API only accepts HS256; `alg=none` must be rejected."""
    payload = jwt.decode(admin_token, options={"verify_signature": False})
    forged = jwt.encode(payload, key="", algorithm="none")
    r = client.get("/api/doctors", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_expired_token_returns_401(client, expired_token):
    r = client.get(
        "/api/doctors", headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert r.status_code == 401
    detail = r.json()["detail"].lower()
    assert "expir" in detail  # "La sesión ha expirado..."


def test_token_with_non_integer_sub_returns_401(client):
    """A correctly-signed token whose `sub` is not an integer must be rejected."""
    import time as _time

    now = int(_time.time())
    forged = jwt.encode(
        {"sub": "not-an-int", "iat": now, "exp": now + 60},
        settings.secret_key,
        algorithm=ALGORITHM,
    )
    r = client.get("/api/doctors", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# Positive control: a valid token DOES reach the endpoint, so the 401s
# above are attributable to the auth layer and not to something else.
# ---------------------------------------------------------------------------
def test_valid_token_reaches_admin_endpoint(client, auth_headers):
    r = client.get("/api/doctors", headers=auth_headers)
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# Boundary: the public schedule does NOT use JWT, so it must not return 401.
# (RF-10's own IP restriction is tested in test_public_schedule.py.)
# ---------------------------------------------------------------------------
def test_public_schedule_is_not_behind_jwt(client):
    r = client.get("/api/public-schedule")
    # Internal client (127.0.0.1) and no Authorization header: 200, not 401.
    assert r.status_code == 200, r.text