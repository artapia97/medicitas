"""Playwright E2E fixtures.

E2E tests talk to a real uvicorn server running in a subprocess, with
its own environment and its own temporary SQLite database. The test
process never imports `app` — everything goes through HTTP and the
browser. This keeps the E2E suite fully isolated from the integration
suite's DB, engine and (frozen) clock.

Overrides in this file take precedence over tests/conftest.py for
everything under tests/e2e/:

- `frozen_time` is replaced by a no-op: the browser and the server run
  in real wall-clock time, and the Playwright plugin's timeouts depend
  on real `monotonic()`.

Fixtures for seeding data (`make_specialty`, `make_doctor`, `make_patient`)
use a session-scoped `api` client and unique per-call suffixes so tests
running against the same E2E DB don't collide.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest


# ---------------------------------------------------------------------------
# E2E environment. These constants are the single source of truth used both
# by `live_server` (to build the subprocess env) and by `admin_credentials`
# (to feed the form fields in the tests).
# ---------------------------------------------------------------------------
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "test-password-123"
ADMIN_FULL_NAME = "Administrador E2E"

_E2E_DB_DIR: Path = Path(tempfile.mkdtemp(prefix="medicitas_e2e_"))
_E2E_DB_FILE: Path = _E2E_DB_DIR / "medicitas_e2e.db"


@pytest.fixture(scope="session", autouse=True)
def _cleanup_e2e_db_dir():
    """Remove the E2E temporary SQLite directory at the end of the session."""
    yield
    shutil.rmtree(_E2E_DB_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def frozen_time():
    """Override the parent conftest's frozen clock for E2E tests.

    The browser and the uvicorn subprocess both use real time; freezing
    the pytest process would only add noise around Playwright's timeout
    measurements. Tests that need a specific date do so by choosing the
    date on the UI, not by moving the clock.
    """
    yield None


@pytest.fixture(scope="session")
def admin_credentials() -> dict:
    """Credentials the E2E server has been seeded with."""
    return {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session")
def live_server() -> str:
    """Launch uvicorn against a dedicated DB and yield its base URL."""
    port = _free_port()
    env = os.environ.copy()
    env.update({
        "SECRET_KEY": "e2e-secret-key-not-for-production",
        "ADMIN_USERNAME": ADMIN_USERNAME,
        "ADMIN_PASSWORD": ADMIN_PASSWORD,
        "ADMIN_FULL_NAME": ADMIN_FULL_NAME,
        "JWT_EXPIRATION_MINUTES": "60",
        "DATABASE_FILENAME": _E2E_DB_FILE.as_posix(),
        "LOAD_SAMPLE_DATA": "false",
        "INTERNAL_NETWORKS": "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",
        "PYTHONUNBUFFERED": "1",
    })

    proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", str(port),
            "--log-level", "warning",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else b""
            err = proc.stderr.read() if proc.stderr else b""
            raise RuntimeError(
                f"uvicorn exited during startup (code={proc.returncode}): "
                f"{err.decode(errors='replace') or out.decode(errors='replace')}"
            )
        try:
            r = httpx.get(f"{base_url}/docs", timeout=1.0)
            if r.status_code == 200:
                break
        except httpx.HTTPError as exc:  # not up yet
            last_error = exc
        time.sleep(0.1)
    else:
        proc.terminate()
        raise RuntimeError(
            f"uvicorn did not become ready at {base_url} in 30s: {last_error}"
        )

    yield base_url

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


@pytest.fixture
def browser_context_args(browser_context_args, live_server):
    """Desktop viewport (RNF-05: 1280 px) and the E2E server as base URL."""
    return {
        **browser_context_args,
        "base_url": live_server,
        "viewport": {"width": 1280, "height": 800},
    }


# ---------------------------------------------------------------------------
# API seeding helpers.
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def api(live_server) -> httpx.Client:
    """Authenticated httpx client against the E2E server (admin session)."""
    client = httpx.Client(base_url=live_server, timeout=10)
    r = client.post(
        "/api/auth/login",
        json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    assert r.status_code == 200, r.text
    client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    yield client
    client.close()


@pytest.fixture
def next_business_date():
    """Return a future weekday (Mon-Sat) at least `offset_days` from today.

    Skips Sundays because the app rejects Sunday appointments. Since the
    E2E server uses real wall-clock time (no frozen clock), tests must use
    future dates so that slot availability and the server-side "no past
    appointments" check both allow the booking.
    """
    def _next(offset_days: int = 2) -> date:
        d = date.today() + timedelta(days=offset_days)
        while d.weekday() == 6:  # Sunday
            d += timedelta(days=1)
        return d
    return _next


@pytest.fixture
def make_specialty(api):
    def _make(name=None, description="Especialidad E2E"):
        suffix = uuid.uuid4().hex[:8]
        r = api.post(
            "/api/specialties",
            json={"name": name or f"Esp-{suffix}", "description": description},
        )
        assert r.status_code == 201, r.text
        return r.json()
    return _make


@pytest.fixture
def make_doctor(api, make_specialty):
    def _make(
        specialty_id=None, first_name=None, last_name=None,
        license_number=None, phone=None, email=None,
    ):
        suffix = uuid.uuid4().hex[:8]
        if specialty_id is None:
            specialty_id = make_specialty()["id"]
        r = api.post(
            "/api/doctors",
            json={
                "first_name": first_name or f"Doc{suffix}",
                "last_name": last_name or f"E2E{suffix}",
                "license_number": license_number or f"LIC-{suffix}",
                "phone": phone,
                "email": email,
                "specialty_id": specialty_id,
            },
        )
        assert r.status_code == 201, r.text
        return r.json()
    return _make


@pytest.fixture
def make_patient(api):
    def _make(
        national_id=None, first_name=None, last_name=None,
        birth_date=None, phone=None, email=None,
    ):
        suffix = uuid.uuid4().hex[:8]
        r = api.post(
            "/api/patients",
            json={
                "national_id": national_id or f"E2E{suffix}",
                "first_name": first_name or f"Pac{suffix}",
                "last_name": last_name or f"Per{suffix}",
                "birth_date": birth_date,
                "phone": phone or f"099{uuid.uuid4().int % 10**7:07d}",
                "email": email,
            },
        )
        assert r.status_code == 201, r.text
        return r.json()
    return _make