"""RF-08: appointment listing and filtering.

Rules derived from the design:
- sorted by date and time;
- each row shows date, time, patient, doctor, specialty, reason, status;
- filters combine with AND (doctor_id, specialty_id, patient_id, date, status);
- clearing filters returns the full list;
- empty result returns an empty list (the frontend renders the message).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

TEST_TODAY = date(2026, 1, 7)      # Wednesday, frozen at 10:15 Guayaquil
TEST_TOMORROW = date(2026, 1, 8)   # Thursday
TEST_FRIDAY = date(2026, 1, 9)     # Friday


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _list(client, auth_headers, **params):
    return client.get("/api/appointments", params=params, headers=auth_headers)


def _create(client, auth_headers, doctor, patient, *, date_, start, reason="X"):
    return client.post(
        "/api/appointments",
        json={
            "patient_id": patient["id"],
            "doctor_id": doctor["id"],
            "date": date_.isoformat() if not isinstance(date_, str) else date_,
            "start_time": start,
            "reason": reason,
        },
        headers=auth_headers,
    )


def _fixture_4_appointments(client, auth_headers, make_doctor, make_patient):
    """Four appointments spanning two doctors, two specialties, three patients,
    three dates and two statuses."""
    d1 = make_doctor(first_name="Ana", last_name="Uno")   # auto specialty s1
    d2 = make_doctor(first_name="Luis", last_name="Dos")  # auto specialty s2
    p1 = make_patient(first_name="Juan", last_name="López")
    p2 = make_patient(first_name="Ana", last_name="Torres")
    p3 = make_patient(first_name="Pedro", last_name="Ramírez")

    a1 = _create(client, auth_headers, d1, p1, date_=TEST_TOMORROW, start="11:00")
    a2 = _create(client, auth_headers, d1, p2, date_=TEST_FRIDAY, start="09:00")
    a3 = _create(client, auth_headers, d2, p1, date_=TEST_TOMORROW, start="11:30")
    a4 = _create(client, auth_headers, d2, p3, date_=TEST_FRIDAY, start="10:00")
    for r in (a1, a2, a3, a4):
        assert r.status_code == 201, r.text

    # Cancel a2 (d1 with p2 on Friday).
    r_cancel = client.patch(
        f"/api/appointments/{a2.json()['id']}",
        json={"status": "CANCELLED"},
        headers=auth_headers,
    )
    assert r_cancel.status_code == 200

    return {
        "d1": d1, "d2": d2, "p1": p1, "p2": p2, "p3": p3,
        "a1": a1.json(), "a2": a2.json(), "a3": a3.json(), "a4": a4.json(),
    }


# ---------------------------------------------------------------------------
# Base listing
# ---------------------------------------------------------------------------
def test_list_empty(client, auth_headers):
    r = _list(client, auth_headers)
    assert r.status_code == 200
    assert r.json() == []


def test_list_returns_all_ordered_by_date_then_time(
    client, auth_headers, make_doctor, make_patient,
):
    _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(client, auth_headers)
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 4

    keys = [
        (item["date"], item["start_time"])
        for item in items
    ]
    assert keys == sorted(keys)


def test_each_item_has_fields_required_by_rf08(
    client, auth_headers, make_doctor, make_patient,
):
    """RF-08: cada cita muestra fecha, hora, paciente, médico, especialidad,
    motivo y estado."""
    _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    items = _list(client, auth_headers).json()

    required = {
        "date", "start_time", "end_time",
        "patient_first_name", "patient_last_name",
        "doctor_first_name", "doctor_last_name",
        "specialty_name", "reason", "status",
    }
    for item in items:
        assert required.issubset(item.keys()), item


# ---------------------------------------------------------------------------
# Individual filters
# ---------------------------------------------------------------------------
def test_filter_by_doctor_id(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(client, auth_headers, doctor_id=fx["d1"]["id"])
    assert r.status_code == 200
    ids = {a["id"] for a in r.json()}
    assert ids == {fx["a1"]["id"], fx["a2"]["id"]}


def test_filter_by_specialty_id(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(client, auth_headers, specialty_id=fx["d1"]["specialty_id"])
    assert r.status_code == 200
    ids = {a["id"] for a in r.json()}
    assert ids == {fx["a1"]["id"], fx["a2"]["id"]}


def test_filter_by_patient_id(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(client, auth_headers, patient_id=fx["p1"]["id"])
    assert r.status_code == 200
    ids = {a["id"] for a in r.json()}
    assert ids == {fx["a1"]["id"], fx["a3"]["id"]}


def test_filter_by_date(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(client, auth_headers, date=TEST_TOMORROW.isoformat())
    assert r.status_code == 200
    ids = {a["id"] for a in r.json()}
    assert ids == {fx["a1"]["id"], fx["a3"]["id"]}


@pytest.mark.parametrize("status_filter, expected_ids_key", [
    ("SCHEDULED", {"a1", "a3", "a4"}),
    ("CANCELLED", {"a2"}),
])
def test_filter_by_status(
    client, auth_headers, make_doctor, make_patient,
    status_filter, expected_ids_key,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(client, auth_headers, status=status_filter)
    assert r.status_code == 200
    ids = {a["id"] for a in r.json()}
    expected = {fx[k]["id"] for k in expected_ids_key}
    assert ids == expected


@pytest.mark.parametrize("terminal", ["ATTENDED", "NO_SHOW"])
def test_filter_by_terminal_status(
    client, auth_headers, frozen_time, make_doctor, make_patient, terminal,
):
    """ATTENDED and NO_SHOW also filter correctly."""
    doctor = make_doctor()
    patient = make_patient()
    r_create = _create(
        client, auth_headers, doctor, patient,
        date_=TEST_TODAY, start="10:30",
    )
    assert r_create.status_code == 201
    aid = r_create.json()["id"]

    # Advance past the slot start so the transition is legal.
    frozen_time.move_to(datetime(2026, 1, 7, 15, 45, tzinfo=timezone.utc))  # 10:45

    assert client.patch(
        f"/api/appointments/{aid}",
        json={"status": terminal},
        headers=auth_headers,
    ).status_code == 200

    r = _list(client, auth_headers, status=terminal)
    assert r.status_code == 200
    assert [a["id"] for a in r.json()] == [aid]


def test_filter_by_invalid_status_returns_422(client, auth_headers):
    r = _list(client, auth_headers, status="NOT_A_STATUS")
    assert r.status_code == 422
    assert "status" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Combined filters (AND semantics)
# ---------------------------------------------------------------------------
def test_combined_doctor_and_date(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(
        client, auth_headers,
        doctor_id=fx["d1"]["id"], date=TEST_TOMORROW.isoformat(),
    )
    assert r.status_code == 200
    assert [a["id"] for a in r.json()] == [fx["a1"]["id"]]


def test_combined_patient_and_status(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(
        client, auth_headers,
        patient_id=fx["p1"]["id"], status="SCHEDULED",
    )
    assert r.status_code == 200
    ids = {a["id"] for a in r.json()}
    # a1 SCHEDULED for p1/d1, a3 SCHEDULED for p1/d2. Both match.
    assert ids == {fx["a1"]["id"], fx["a3"]["id"]}


def test_combined_specialty_and_status(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    r = _list(
        client, auth_headers,
        specialty_id=fx["d1"]["specialty_id"],
        status="CANCELLED",
    )
    assert r.status_code == 200
    assert [a["id"] for a in r.json()] == [fx["a2"]["id"]]


def test_combined_filters_no_match_returns_empty(
    client, auth_headers, make_doctor, make_patient,
):
    fx = _fixture_4_appointments(client, auth_headers, make_doctor, make_patient)
    # d1 never has an appointment on TEST_FRIDAY with status SCHEDULED
    # (a2 is CANCELLED, a4 belongs to d2).
    r = _list(
        client, auth_headers,
        doctor_id=fx["d1"]["id"],
        date=TEST_FRIDAY.isoformat(),
        status="SCHEDULED",
    )
    assert r.status_code == 200
    assert r.json() == []


# ---------------------------------------------------------------------------
# Filter with nonexistent ids returns empty (not 404)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("param", ["doctor_id", "specialty_id", "patient_id"])
def test_filter_with_nonexistent_id_returns_empty(client, auth_headers, param):
    r = _list(client, auth_headers, **{param: 999_999})
    assert r.status_code == 200
    assert r.json() == []