"""RF-04 and RF-05: patient management and search.

Rules derived from the design:
- national_id, first_name, last_name, phone required;
- national_id unique;
- birth_date optional, must not be in the future;
- is_active required on PUT;
- deactivation blocked by future SCHEDULED appointments (409 with count);
- patients never deleted;
- search by cédula or name, total or partial, case- and accent-insensitive.
"""
from __future__ import annotations

from datetime import date

import pytest

TEST_TODAY = date(2026, 1, 7)      # Wednesday, frozen at 10:15 Guayaquil
TEST_TOMORROW = date(2026, 1, 8)   # Thursday


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _base_payload(**overrides):
    payload = {
        "national_id": "0102030405",
        "first_name": "Juan",
        "last_name": "López",
        "birth_date": None,
        "phone": "0980000001",
        "email": "juan@example.com",
    }
    payload.update(overrides)
    return payload


def _update(client, auth_headers, patient, **overrides):
    payload = {
        "national_id": patient["national_id"],
        "first_name": patient["first_name"],
        "last_name": patient["last_name"],
        "birth_date": patient["birth_date"],
        "phone": patient["phone"],
        "email": patient["email"],
        "is_active": patient["is_active"],
    }
    payload.update(overrides)
    return client.put(
        f"/api/patients/{patient['id']}", json=payload, headers=auth_headers,
    )


def _deactivate(client, auth_headers, patient):
    return _update(client, auth_headers, patient, is_active=False)


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------
def test_create_patient_returns_201(client, auth_headers):
    r = client.post(
        "/api/patients", json=_base_payload(), headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["national_id"] == "0102030405"
    assert body["first_name"] == "Juan"
    assert body["last_name"] == "López"
    assert body["phone"] == "0980000001"
    assert body["is_active"] is True


def test_create_patient_without_optional_fields(client, auth_headers):
    r = client.post(
        "/api/patients",
        json={
            "national_id": "0102030499",
            "first_name": "Ana",
            "last_name": "Torres",
            "phone": "0980000002",
        },
        headers=auth_headers,
    )
    assert r.status_code == 201
    body = r.json()
    assert body["birth_date"] is None
    assert body["email"] is None


@pytest.mark.parametrize(
    "missing_field", ["national_id", "first_name", "last_name", "phone"],
)
def test_create_missing_required_field_returns_422(
    client, auth_headers, missing_field,
):
    payload = _base_payload()
    del payload[missing_field]
    r = client.post("/api/patients", json=payload, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert missing_field in r.json()["detail"]


def test_create_with_birth_date_today_accepted(client, auth_headers):
    """Birth date equal to 'today' (frozen 2026-01-07) is not future."""
    r = client.post(
        "/api/patients",
        json=_base_payload(birth_date="2026-01-07"),
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text


def test_create_with_future_birth_date_rejected(client, auth_headers):
    r = client.post(
        "/api/patients",
        json=_base_payload(birth_date="2026-01-08"),
        headers=auth_headers,
    )
    assert r.status_code == 422
    assert "birth_date" in r.json()["detail"]


def test_create_duplicate_national_id_returns_409(client, auth_headers):
    assert client.post(
        "/api/patients", json=_base_payload(), headers=auth_headers,
    ).status_code == 201

    r = client.post(
        "/api/patients",
        json=_base_payload(email="other@example.com"),
        headers=auth_headers,
    )
    assert r.status_code == 409
    assert "detail" in r.json()


def test_create_invalid_email_rejected(client, auth_headers):
    r = client.post(
        "/api/patients",
        json=_base_payload(email="not-an-email"),
        headers=auth_headers,
    )
    assert r.status_code == 422
    assert "email" in r.json()["detail"]


def test_create_national_id_too_long_rejected(client, auth_headers):
    r = client.post(
        "/api/patients",
        json=_base_payload(national_id="1" * 21),
        headers=auth_headers,
    )
    assert r.status_code == 422
    assert "national_id" in r.json()["detail"]


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------
def test_list_patients_empty(client, auth_headers):
    r = client.get("/api/patients", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == []


def test_list_patients_returns_all(client, auth_headers, make_patient):
    p1 = make_patient()
    p2 = make_patient()
    r = client.get("/api/patients", headers=auth_headers)
    assert r.status_code == 200
    ids = {p["id"] for p in r.json()}
    assert ids == {p1["id"], p2["id"]}


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------
def test_update_basic_fields(client, auth_headers, make_patient):
    patient = make_patient(first_name="Juan", last_name="López")
    r = _update(
        client, auth_headers, patient,
        first_name="Juan Carlos", last_name="López Ruiz",
        phone="0999999999", email="nuevo@example.com",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["first_name"] == "Juan Carlos"
    assert body["last_name"] == "López Ruiz"
    assert body["phone"] == "0999999999"
    assert body["email"] == "nuevo@example.com"


def test_update_same_national_id_accepted(client, auth_headers, make_patient):
    patient = make_patient()
    r = _update(client, auth_headers, patient, first_name="Otro")
    assert r.status_code == 200, r.text


def test_update_to_existing_national_id_returns_409(
    client, auth_headers, make_patient,
):
    p1 = make_patient(national_id="ID-AAA")
    p2 = make_patient(national_id="ID-BBB")

    r = _update(client, auth_headers, p2, national_id="ID-AAA")
    assert r.status_code == 409, r.text
    assert "detail" in r.json()

    # Neither patient's national_id changed.
    r_list = client.get("/api/patients", headers=auth_headers)
    by_id = {p["id"]: p for p in r_list.json()}
    assert by_id[p1["id"]]["national_id"] == "ID-AAA"
    assert by_id[p2["id"]]["national_id"] == "ID-BBB"


def test_update_missing_is_active_returns_422(
    client, auth_headers, make_patient,
):
    patient = make_patient()
    payload = {
        "national_id": patient["national_id"],
        "first_name": patient["first_name"],
        "last_name": patient["last_name"],
        "birth_date": patient["birth_date"],
        "phone": patient["phone"],
        "email": patient["email"],
        # is_active intentionally omitted
    }
    r = client.put(
        f"/api/patients/{patient['id']}", json=payload, headers=auth_headers,
    )
    assert r.status_code == 422
    assert "is_active" in r.json()["detail"]


def test_update_nonexistent_returns_404(client, auth_headers):
    r = client.put(
        "/api/patients/999999",
        json=_base_payload(is_active=True),
        headers=auth_headers,
    )
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Deactivate / reactivate
# ---------------------------------------------------------------------------
def test_deactivate_patient_without_appointments(
    client, auth_headers, make_patient,
):
    patient = make_patient()
    r = _deactivate(client, auth_headers, patient)
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is False


def test_reactivate_patient(client, auth_headers, make_patient):
    patient = make_patient()
    assert _deactivate(client, auth_headers, patient).status_code == 200

    r = _update(client, auth_headers, patient, is_active=True)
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
    assert make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    ).status_code == 201

    r = _deactivate(client, auth_headers, patient)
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

    r = _deactivate(client, auth_headers, patient)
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

    r = _deactivate(client, auth_headers, patient)
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is False


def test_deactivate_allowed_if_scheduled_appointment_has_passed(
    client, auth_headers, frozen_time,
    make_doctor, make_patient, make_appointment,
):
    """A SCHEDULED appointment whose hour has passed is not 'future'."""
    from datetime import datetime, timezone
    doctor = make_doctor()
    patient = make_patient()
    r_appt = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="10:30",
    )
    assert r_appt.status_code == 201

    frozen_time.move_to(datetime(2026, 1, 7, 16, 0, tzinfo=timezone.utc))  # 11:00

    r = _deactivate(client, auth_headers, patient)
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------------------
# No deletion (RF-04: "Los pacientes no se eliminan")
# ---------------------------------------------------------------------------
def test_delete_endpoint_not_exposed(client, auth_headers, make_patient):
    patient = make_patient()
    r = client.delete(f"/api/patients/{patient['id']}", headers=auth_headers)
    assert r.status_code in (404, 405), r.text

    r2 = client.get("/api/patients", headers=auth_headers)
    assert any(p["id"] == patient["id"] for p in r2.json())


# ---------------------------------------------------------------------------
# RF-05: search by cédula or name, total or partial
# ---------------------------------------------------------------------------
def _seed_search_patients(make_patient):
    p_lopez = make_patient(
        national_id="0102030405", first_name="Juan", last_name="López",
    )
    p_torres = make_patient(
        national_id="0102030406", first_name="Ana", last_name="Torres",
    )
    p_ramirez = make_patient(
        national_id="1717171717", first_name="Pedro", last_name="Ramírez",
    )
    return {"lopez": p_lopez, "torres": p_torres, "ramirez": p_ramirez}


def test_search_by_full_national_id(
    client, auth_headers, make_patient,
):
    _seed_search_patients(make_patient)
    r = client.get(
        "/api/patients", params={"search": "0102030405"}, headers=auth_headers,
    )
    assert r.status_code == 200
    assert [p["national_id"] for p in r.json()] == ["0102030405"]


def test_search_by_partial_national_id(
    client, auth_headers, make_patient,
):
    _seed_search_patients(make_patient)
    r = client.get(
        "/api/patients", params={"search": "01020304"}, headers=auth_headers,
    )
    assert r.status_code == 200
    ids = {p["national_id"] for p in r.json()}
    assert ids == {"0102030405", "0102030406"}


@pytest.mark.parametrize("query", [
    "López", "lopez", "LOPEZ", "LÓPEZ", "lópez",
])
def test_search_by_last_name_any_case_or_accent(
    client, auth_headers, make_patient, query,
):
    _seed_search_patients(make_patient)
    r = client.get(
        "/api/patients", params={"search": query}, headers=auth_headers,
    )
    assert r.status_code == 200
    assert [p["last_name"] for p in r.json()] == ["López"]


def test_search_by_first_name(client, auth_headers, make_patient):
    _seed_search_patients(make_patient)
    r = client.get(
        "/api/patients", params={"search": "juan"}, headers=auth_headers,
    )
    assert r.status_code == 200
    assert [p["first_name"] for p in r.json()] == ["Juan"]


def test_search_by_partial_last_name(client, auth_headers, make_patient):
    _seed_search_patients(make_patient)
    r = client.get(
        "/api/patients", params={"search": "Torr"}, headers=auth_headers,
    )
    assert r.status_code == 200
    assert [p["last_name"] for p in r.json()] == ["Torres"]


def test_search_no_results(client, auth_headers, make_patient):
    _seed_search_patients(make_patient)
    r = client.get(
        "/api/patients", params={"search": "xyz-no-existe"}, headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json() == []


def test_search_whitespace_only_returns_all(client, auth_headers, make_patient):
    """Search ignored when it only contains whitespace."""
    _seed_search_patients(make_patient)
    r = client.get(
        "/api/patients", params={"search": "   "}, headers=auth_headers,
    )
    assert r.status_code == 200
    assert len(r.json()) == 3


def test_search_combined_with_is_active(client, auth_headers, make_patient):
    p = _seed_search_patients(make_patient)
    assert _deactivate(client, auth_headers, p["torres"]).status_code == 200

    r_active = client.get(
        "/api/patients",
        params={"search": "Torres", "is_active": "true"},
        headers=auth_headers,
    )
    r_inactive = client.get(
        "/api/patients",
        params={"search": "Torres", "is_active": "false"},
        headers=auth_headers,
    )
    assert r_active.json() == []
    assert [x["id"] for x in r_inactive.json()] == [p["torres"]["id"]]