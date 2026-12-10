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
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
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