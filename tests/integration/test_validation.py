"""RNF-04: input validation boundaries.

Covers three families of rules that the rest of the integration suite
exercised only partially:

1. `max_length` per field (the *exceeded* case; the within-limit case
   is covered by the happy-path tests of each resource).
2. Required fields that contain only whitespace → 422. `""` is caught
   by `Field(min_length=1)`, while `"   "` and `"\\t\\n"` pass
   `min_length` and are caught by `_strip_required`.
3. Optional `email` fields that contain only whitespace → stored as
   null. This is a deliberate RNF-04 rule ("descarta los espacios al
   inicio y al final").

The validators live on `<Resource>Base` in `app.schemas` and are shared
by `<Resource>Create` and `<Resource>Update`, so exercising the create
path is enough to hit them.
"""
from __future__ import annotations

import pytest


# ===========================================================================
# Specialty
# ===========================================================================
@pytest.mark.parametrize("field, limit, base_payload", [
    ("name", 100, {"description": None}),
    ("description", 255, {"name": "Especialidad"}),
])
def test_specialty_max_length_rejected(
    client, auth_headers, field, limit, base_payload,
):
    payload = {**base_payload, field: "x" * (limit + 1)}
    r = client.post("/api/specialties", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert field in r.json()["detail"]


@pytest.mark.parametrize("bad_name", ["", "   ", "\t\n"])
def test_specialty_required_name_rejects_blank(client, auth_headers, bad_name):
    r = client.post(
        "/api/specialties",
        json={"name": bad_name, "description": None},
        headers=auth_headers,
    )
    assert r.status_code == 422, r.text
    assert "name" in r.json()["detail"]


# ===========================================================================
# Doctor
# ===========================================================================
@pytest.mark.parametrize("field, limit", [
    ("first_name", 100),
    ("last_name", 100),
    ("license_number", 50),
    ("phone", 20),
    ("email", 150),
])
def test_doctor_max_length_rejected(
    client, auth_headers, make_specialty, field, limit,
):
    spec = make_specialty()
    payload = {
        "first_name": "Ana",
        "last_name": "Pérez",
        "license_number": "LIC-0001",
        "phone": "0991111111",
        "email": "ana@example.com",
        "specialty_id": spec["id"],
    }
    payload[field] = "x" * (limit + 1)
    r = client.post("/api/doctors", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert field in r.json()["detail"]


@pytest.mark.parametrize("field", ["first_name", "last_name", "license_number"])
@pytest.mark.parametrize("bad", ["", "   ", "\t\n"])
def test_doctor_required_field_rejects_blank(
    client, auth_headers, make_specialty, field, bad,
):
    spec = make_specialty()
    payload = {
        "first_name": "Ana",
        "last_name": "Pérez",
        "license_number": "LIC-0001",
        "specialty_id": spec["id"],
    }
    payload[field] = bad
    r = client.post("/api/doctors", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert field in r.json()["detail"]


@pytest.mark.parametrize("bad_email", ["", "   ", "\t\n"])
def test_doctor_whitespace_email_stored_as_null(
    client, auth_headers, make_specialty, bad_email,
):
    spec = make_specialty()
    r = client.post(
        "/api/doctors",
        json={
            "first_name": "Ana",
            "last_name": "Pérez",
            "license_number": "LIC-0001",
            "email": bad_email,
            "specialty_id": spec["id"],
        },
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["email"] is None


# ===========================================================================
# Patient
# ===========================================================================
@pytest.mark.parametrize("field, limit", [
    ("national_id", 20),
    ("first_name", 100),
    ("last_name", 100),
    ("phone", 20),
    ("email", 150),
])
def test_patient_max_length_rejected(client, auth_headers, field, limit):
    payload = {
        "national_id": "0102030405",
        "first_name": "Juan",
        "last_name": "López",
        "phone": "0980000001",
        "email": "juan@example.com",
    }
    payload[field] = "x" * (limit + 1)
    r = client.post("/api/patients", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert field in r.json()["detail"]


@pytest.mark.parametrize(
    "field", ["national_id", "first_name", "last_name", "phone"],
)
@pytest.mark.parametrize("bad", ["", "   ", "\t\n"])
def test_patient_required_field_rejects_blank(
    client, auth_headers, field, bad,
):
    payload = {
        "national_id": "0102030405",
        "first_name": "Juan",
        "last_name": "López",
        "phone": "0980000001",
    }
    payload[field] = bad
    r = client.post("/api/patients", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert field in r.json()["detail"]


@pytest.mark.parametrize("bad_email", ["", "   ", "\t\n"])
def test_patient_whitespace_email_stored_as_null(
    client, auth_headers, bad_email,
):
    r = client.post(
        "/api/patients",
        json={
            "national_id": "0102030405",
            "first_name": "Juan",
            "last_name": "López",
            "phone": "0980000001",
            "email": bad_email,
        },
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["email"] is None


# ===========================================================================
# Appointment (only the max length, since whitespace-only `reason` is
# already covered in test_appointments_create.py)
# ===========================================================================
def test_appointment_reason_max_length_rejected(
    client, auth_headers, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    r = client.post(
        "/api/appointments",
        json={
            "patient_id": patient["id"],
            "doctor_id": doctor["id"],
            "date": "2026-01-08",
            "start_time": "08:00",
            "reason": "x" * 501,
        },
        headers=auth_headers,
    )
    assert r.status_code == 422, r.text
    assert "reason" in r.json()["detail"]