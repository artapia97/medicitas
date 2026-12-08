"""Shared pytest fixtures for all test suites.

IMPORTANT: this module must set the environment variables and import
`app` modules in this exact order. `app.config.Settings()` is created at
import time and reads `.env` and env vars, and `app.database` builds the
SQLAlchemy engine from those settings. Any test that needs a different
configuration would have to reload `app.config` (out of scope here).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import time_machine

# ---------------------------------------------------------------------------
# Environment MUST be configured before importing anything from `app`.
# `DATABASE_FILENAME` is an absolute path (the app's config resolves it
# against PROJECT_ROOT, and an absolute path short-circuits that join).
# ---------------------------------------------------------------------------
_TEST_DB_DIR: Path = Path(tempfile.mkdtemp(prefix="medicitas_tests_"))
_TEST_DB_FILE: Path = _TEST_DB_DIR / "medicitas_test.db"

os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "test-password-123"
os.environ["ADMIN_FULL_NAME"] = "Administrador de Pruebas"
os.environ["JWT_EXPIRATION_MINUTES"] = "60"
os.environ["DATABASE_FILENAME"] = _TEST_DB_FILE.as_posix()
os.environ["LOAD_SAMPLE_DATA"] = "false"
os.environ["INTERNAL_NETWORKS"] = (
    "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
)

# Safe to import app now.
from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.security import ALGORITHM  # noqa: E402
from app.seed import seed_database  # noqa: E402


# ---------------------------------------------------------------------------
# Session cleanup: remove the temporary SQLite directory at the end.
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session", autouse=True)
def _cleanup_test_db_dir():
    yield
    # Release file handles on Windows before deleting.
    engine.dispose()
    shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


# ---------------------------------------------------------------------------
# Frozen clock (autouse). Wednesday 2026-01-07 10:15 America/Guayaquil.
# Guayaquil is UTC-5, so 10:15 local == 15:15 UTC.
#
# `time-machine` patches the C-level clock without replacing the classes
# in the `datetime` module, so `datetime.date`/`datetime.datetime` remain
# the real ones and FastAPI's lazy `Dependant` build works regardless of
# when the first request happens. `tick=True` keeps `time.perf_counter()`
# advancing with real elapsed time, so pytest's duration report stays sane.
# ---------------------------------------------------------------------------
_ANCHOR_UTC = datetime(2026, 1, 7, 15, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def frozen_time():
    """Freeze time so no test depends on the real system clock."""
    with time_machine.travel(_ANCHOR_UTC, tick=True) as traveller:
        yield traveller


# ---------------------------------------------------------------------------
# Database isolation: fresh schema + admin-only row per test.
# NOT autouse: only fixtures that need the app (client_*) pull it in.
# ---------------------------------------------------------------------------
@pytest.fixture
def reset_db():
    """Drop and recreate all tables, then seed only the admin."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed_database()  # no-op except creating the admin (LOAD_SAMPLE_DATA=false)
    yield


# ---------------------------------------------------------------------------
# HTTP clients. `client=` on TestClient sets the ASGI scope's "client"
# tuple, so `request.client.host` reflects the value without patching.
# ---------------------------------------------------------------------------
@pytest.fixture
def client_factory(reset_db):
    """Factory that returns a TestClient bound to a chosen client IP."""

    def _make(ip: str = "127.0.0.1", port: int = 12345) -> TestClient:
        return TestClient(fastapi_app, client=(ip, port))

    return _make


@pytest.fixture
def client(client_factory):
    """TestClient simulating a request from inside the internal network."""
    with client_factory("127.0.0.1", 12345) as c:
        yield c


@pytest.fixture
def external_client(client_factory):
    """TestClient simulating a request from outside the internal network."""
    with client_factory("8.8.8.8", 12345) as c:
        yield c


# ---------------------------------------------------------------------------
# Authentication.
# ---------------------------------------------------------------------------
@pytest.fixture
def admin_credentials() -> dict:
    return {"username": "admin", "password": "test-password-123"}


@pytest.fixture
def admin_token(client, admin_credentials) -> str:
    r = client.post("/api/auth/login", json=admin_credentials)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture
def auth_headers(admin_token) -> dict:
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture
def expired_token() -> str:
    """A correctly-signed JWT whose `exp` is in the past."""
    import jwt

    now = datetime(2020, 1, 1, tzinfo=timezone.utc)
    payload = {
        "sub": "1",
        "iat": now,
        "exp": now + timedelta(minutes=1),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)