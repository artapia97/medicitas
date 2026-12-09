"""RF-03: doctor management.

Rules derived from the design:
- names, last names, license number and specialty required;
- license number unique;
- is_active required on PUT (no silent reactivation);
- deactivation blocked by future SCHEDULED appointments (409 with count);
- list filterable by specialty and by state;
- doctors are never deleted.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

TEST_TODAY = date(2026, 1, 7)      # Wednesday, frozen at 10:15 Guayaquil
TEST_TOMORROW = date(2026, 1, 8)   # Thursday

UTC_1100_GUAYAQUIL = datetime(2026, 1, 7, 16, 0, tzinfo=timezone.utc)  # 11:00


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _base_payload(specialty_id, **overrides):
    payload = {
        "first_name": "Ana",
        "last_name": "Pérez",
        "license_number": "LIC-0001",
        "phone": "0991111111",
        "email": "ana.perez@example.com",
        "specialty_id": specialty_id,
    }
    payload.update(overrides)
    return payload


def _update(client, auth_headers, doctor, **overrides):
    payload = {
        "first_name": doctor["first_name"],
        "last_name": doctor["last_name"],
        "license_number": doctor["license_number"],
        "phone": doctor["phone"],
        "email": doctor["email"],
        "specialty_id": doctor["specialty_id"],
        "is_active": doctor["is_active"],
    }
    payload.update(overrides)
    return client.put(
        f"/api/doctors/{doctor['id']}", json=payload, headers=auth_headers,
    )


def _deactivate(client, auth_headers, doctor):
    return _update(client, auth_headers, doctor, is_active=False)


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------
def test_create_doctor_returns_201(client, auth_headers, make_specialty):
    spec = make_specialty(name="Medicina General")
    r = client.post(
        "/api/doctors",
        json=_base_payload(spec["id"]),
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["first_name"] == "Ana"
    assert body["last_name"] == "Pérez"
    assert body["license_number"] == "LIC-0001"
    assert body["specialty_id"] == spec["id"]
    assert body["specialty_name"] == "Medicina General"
    assert body["is_active"] is True


def test_create_doctor_without_optional_fields(
    client, auth_headers, make_specialty,
):
    spec = make_specialty()
    r = client.post(
        "/api/doctors",
        json={
            "first_name": "Luis",
            "last_name": "Gómez",
            "license_number": "LIC-0002",
            "specialty_id": spec["id"],
        },
        headers=auth_headers,
    )
    assert r.status_code == 201
    body = r.json()
    assert body["phone"] is None
    assert body["email"] is None


@pytest.mark.parametrize(
    "missing_field",
    ["first_name", "last_name", "license_number", "specialty_id"],
)
def test_create_missing_required_field_returns_422(
    client, auth_headers, make_specialty, missing_field,
):
    spec = make_specialty()
    payload = _base_payload(spec["id"])
    del payload[missing_field]
    r = client.post("/api/doctors", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert missing_field in r.json()["detail"]


def test_create_invalid_email_rejected(client, auth_headers, make_specialty):
    spec = make_specialty()
    r = client.post(
        "/api/doctors",
        json=_base_payload(spec["id"], email="not-an-email"),
        headers=auth_headers,
    )
    assert r.status_code == 422
    assert "email" in r.json()["detail"]


def test_create_with_nonexistent_specialty_returns_404(
    client, auth_headers,
):
    r = client.post(
        "/api/doctors",
        json=_base_payload(999_999),
        headers=auth_headers,
    )
    assert r.status_code == 404
    assert "detail" in r.json()


def test_create_duplicate_license_returns_409(
    client, auth_headers, make_specialty,
):
    spec = make_specialty()
    assert client.post(
        "/api/doctors", json=_base_payload(spec["id"]), headers=auth_headers,
    ).status_code == 201

    r = client.post(
        "/api/doctors",
        json=_base_payload(spec["id"], email="other@example.com"),
        headers=auth_headers,
    )
    assert r.status_code == 409
    assert "detail" in r.json()


# ---------------------------------------------------------------------------
# List and filters
# ---------------------------------------------------------------------------
def test_list_doctors_empty(client, auth_headers):
    r = client.get("/api/doctors", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == []


def test_list_doctors_returns_all(client, auth_headers, make_doctor):
    d1 = make_doctor()
    d2 = make_doctor()
    r = client.get("/api/doctors", headers=auth_headers)
    assert r.status_code == 200
    ids = {d["id"] for d in r.json()}
    assert ids == {d1["id"], d2["id"]}


def test_filter_by_specialty(client, auth_headers, make_doctor, make_specialty):
    spec_a = make_specialty(name="EspA")
    spec_b = make_specialty(name="EspB")
    d_a1 = make_doctor(specialty_id=spec_a["id"])
    d_a2 = make_doctor(specialty_id=spec_a["id"])
    d_b = make_doctor(specialty_id=spec_b["id"])

    r = client.get(
        f"/api/doctors?specialty_id={spec_a['id']}", headers=auth_headers,
    )
    assert r.status_code == 200
    ids = {d["id"] for d in r.json()}
    assert ids == {d_a1["id"], d_a2["id"]}
    assert d_b["id"] not in ids


def test_filter_by_is_active(client, auth_headers, make_doctor):
    active = make_doctor()
    inactive = make_doctor()
    assert _deactivate(client, auth_headers, inactive).status_code == 200

    r_active = client.get("/api/doctors?is_active=true", headers=auth_headers)
    r_inactive = client.get("/api/doctors?is_active=false", headers=auth_headers)

    assert {d["id"] for d in r_active.json()} == {active["id"]}
    assert {d["id"] for d in r_inactive.json()} == {inactive["id"]}


def test_filter_combined(client, auth_headers, make_doctor, make_specialty):
    spec_a = make_specialty(name="EspA")
    spec_b = make_specialty(name="EspB")
    a_active = make_doctor(specialty_id=spec_a["id"])
    a_inactive = make_doctor(specialty_id=spec_a["id"])
    b_active = make_doctor(specialty_id=spec_b["id"])
    assert _deactivate(client, auth_headers, a_inactive).status_code == 200

    r = client.get(
        f"/api/doctors?specialty_id={spec_a['id']}&is_active=true",
        headers=auth_headers,
    )
    assert r.status_code == 200
    ids = {d["id"] for d in r.json()}
    assert ids == {a_active["id"]}
    assert a_inactive["id"] not in ids
    assert b_active["id"] not in ids


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------
def test_update_basic_fields(client, auth_headers, make_doctor):
    doctor = make_doctor(first_name="Ana", last_name="Pérez")
    r = _update(
        client, auth_headers, doctor,
        first_name="Ana María", last_name="Pérez Gómez",
        phone="0999999999", email="nuevo@example.com",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["first_name"] == "Ana María"
    assert body["last_name"] == "Pérez Gómez"
    assert body["phone"] == "0999999999"
    assert body["email"] == "nuevo@example.com"


def test_update_same_license_accepted(client, auth_headers, make_doctor):
    doctor = make_doctor()
    r = _update(client, auth_headers, doctor, first_name="OtroNombre")
    assert r.status_code == 200, r.text


def test_update_to_existing_license_returns_409(
    client, auth_headers, make_doctor,
):
    d1 = make_doctor(license_number="LIC-A")
    d2 = make_doctor(license_number="LIC-B")

    r = _update(client, auth_headers, d2, license_number="LIC-A")
    assert r.status_code == 409, r.text
    assert "detail" in r.json()

    # Neither doctor's license changed: d1 keeps LIC-A, d2 keeps LIC-B.
    r_list = client.get("/api/doctors", headers=auth_headers)
    assert r_list.status_code == 200
    by_id = {d["id"]: d for d in r_list.json()}
    assert by_id[d1["id"]]["license_number"] == "LIC-A"
    assert by_id[d2["id"]]["license_number"] == "LIC-B"


def test_update_missing_is_active_returns_422(
    client, auth_headers, make_doctor,
):
    doctor = make_doctor()
    payload = {
        "first_name": doctor["first_name"],
        "last_name": doctor["last_name"],
        "license_number": doctor["license_number"],
        "phone": doctor["phone"],
        "email": doctor["email"],
        "specialty_id": doctor["specialty_id"],
        # is_active intentionally omitted
    }
    r = client.put(
        f"/api/doctors/{doctor['id']}", json=payload, headers=auth_headers,
    )
    assert r.status_code == 422
    assert "is_active" in r.json()["detail"]


def test_update_nonexistent_returns_404(client, auth_headers):
    r = client.put(
        "/api/doctors/999999",
        json=_base_payload(1, is_active=True),
        headers=auth_headers,
    )
    assert r.status_code == 404


def test_update_nonexistent_specialty_returns_404(
    client, auth_headers, make_doctor,
):
    doctor = make_doctor()
    r = _update(client, auth_headers, doctor, specialty_id=999_999)
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Deactivate / reactivate
# ---------------------------------------------------------------------------
def test_deactivate_doctor_without_appointments(
    client, auth_headers, make_doctor,
):
    doctor = make_doctor()
    r = _deactivate(client, auth_headers, doctor)
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is False


def test_reactivate_doctor(client, auth_headers, make_doctor):
    doctor = make_doctor()
    assert _deactivate(client, auth_headers, doctor).status_code == 200

    r = _update(client, auth_headers, doctor, is_active=True)
    assert r.status_code == 200
    assert r.json()["is_active"] is True


# ---------------------------------------------------------------------------
# Deactivation blocked by future SCHEDULED appointments
# ---------------------------------------------------------------------------
def test_deactivate_blocked_by_future_scheduled(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()
    r_appt = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    )
    assert r_appt.status_code == 201, r_appt.text

    r = _deactivate(client, auth_headers, doctor)
    assert r.status_code == 409, r.text
    assert "tiene 1 cita" in r.json()["detail"]


def test_deactivate_blocked_shows_total_count(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()
    assert make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    ).status_code == 201
    assert make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:30",
    ).status_code == 201

    r = _deactivate(client, auth_headers, doctor)
    assert r.status_code == 409
    assert "tiene 2 cita" in r.json()["detail"]


def test_deactivate_allowed_if_only_cancelled_future_appointments(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()
    r_appt = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    )
    assert r_appt.status_code == 201
    assert client.patch(
        f"/api/appointments/{r_appt.json()['id']}",
        json={"status": "CANCELLED"},
        headers=auth_headers,
    ).status_code == 200

    r = _deactivate(client, auth_headers, doctor)
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is False


def test_deactivate_allowed_if_scheduled_appointment_has_passed(
    client, auth_headers, frozen_time,
    make_doctor, make_patient, make_appointment,
):
    """A SCHEDULED appointment whose hour has passed is not 'future'."""
    doctor = make_doctor()
    patient = make_patient()
    r_appt = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="10:30",
    )
    assert r_appt.status_code == 201

    # Advance past the slot start; the appointment is no longer "future".
    frozen_time.move_to(UTC_1100_GUAYAQUIL)

    r = _deactivate(client, auth_headers, doctor)
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------------------
# No deletion (RF-03: "Los médicos no se eliminan")
# ---------------------------------------------------------------------------
def test_delete_endpoint_not_exposed(client, auth_headers, make_doctor):
    doctor = make_doctor()
    r = client.delete(f"/api/doctors/{doctor['id']}", headers=auth_headers)
    assert r.status_code in (404, 405), r.text

    r2 = client.get("/api/doctors", headers=auth_headers)
    assert any(d["id"] == doctor["id"] for d in r2.json())