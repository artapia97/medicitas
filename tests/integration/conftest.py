"""Fixtures for integration tests: domain factories backed by the API."""
from __future__ import annotations

from datetime import date as _date, time as _time

import pytest


def _iso(value):
    """Turn Python date/time/datetime into an ISO string for JSON bodies.

    `httpx` serializes the request body with `json.dumps`, which cannot
    handle `datetime.date`/`time`/`datetime`. `datetime` is a subclass of
    `date`, so checking `(date, time)` already covers all three.
    Anything else (including None and str) passes through unchanged.
    """
    if isinstance(value, (_date, _time)):
        return value.isoformat()
    return value


@pytest.fixture
def make_specialty(client, auth_headers):
    counter = {"n": 0}

    def _make(
        name: str | None = None,
        description: str | None = "Especialidad de prueba",
    ) -> dict:
        counter["n"] += 1
        payload = {
            "name": name or f"Especialidad {counter['n']}",
            "description": description,
        }
        r = client.post("/api/specialties", json=payload, headers=auth_headers)
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture
def make_doctor(client, auth_headers, make_specialty):
    counter = {"n": 0}

    def _make(
        specialty_id: int | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        license_number: str | None = None,
        phone: str | None = None,
        email: str | None = None,
    ) -> dict:
        counter["n"] += 1
        n = counter["n"]
        if specialty_id is None:
            specialty_id = make_specialty()["id"]
        payload = {
            "first_name": first_name or f"Doc{n}",
            "last_name": last_name or f"Tor{n}",
            "license_number": license_number or f"LIC-{n:04d}",
            "phone": phone,
            "email": email,
            "specialty_id": specialty_id,
        }
        r = client.post("/api/doctors", json=payload, headers=auth_headers)
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture
def make_patient(client, auth_headers):
    counter = {"n": 0}

    def _make(
        national_id: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        birth_date=None,  # str | datetime.date | None
        phone: str | None = None,
        email: str | None = None,
    ) -> dict:
        counter["n"] += 1
        n = counter["n"]
        payload = {
            "national_id": national_id or f"ID{n:010d}",
            "first_name": first_name or f"Pac{n}",
            "last_name": last_name or f"Per{n}",
            "birth_date": _iso(birth_date),
            "phone": phone or f"099000000{n:02d}",
            "email": email,
        }
        r = client.post("/api/patients", json=payload, headers=auth_headers)
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture
def make_appointment(client, auth_headers):
    """Returns the raw Response so tests assert on status and error format."""

    def _make(
        patient_id: int,
        doctor_id: int,
        date,  # str | datetime.date
        start_time,  # str | datetime.time
        reason: str = "Consulta de prueba",
    ):
        payload = {
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "date": _iso(date),
            "start_time": _iso(start_time),
            "reason": reason,
        }
        return client.post("/api/appointments", json=payload, headers=auth_headers)

    return _make