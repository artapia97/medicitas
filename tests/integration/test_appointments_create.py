"""P1: appointment creation rules (RF-07).

Priority: cross-booking prevention for doctors and patients.
Calendar constants derive from the frozen clock in tests/conftest.py:
Wednesday 2026-01-07 10:15 America/Guayaquil.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal
from app.models import Appointment
from app.services import appointments as appointments_service

TEST_TODAY = date(2026, 1, 7)       # Wednesday (frozen "today")
TEST_YESTERDAY = date(2026, 1, 6)   # Tuesday
TEST_TOMORROW = date(2026, 1, 8)    # Thursday
TEST_SATURDAY = date(2026, 1, 10)   # Saturday, business day
TEST_SUNDAY = date(2026, 1, 11)     # Sunday, no attention


# ---------------------------------------------------------------------------
# Doctor double-booking
# ---------------------------------------------------------------------------
def test_doctor_double_booking_rejected(make_doctor, make_patient, make_appointment):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()

    r1 = make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="08:00",
    )
    assert r1.status_code == 201, r1.text

    r2 = make_appointment(
        patient_id=p2["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="08:00",
    )
    assert r2.status_code == 409
    assert "detail" in r2.json()


def test_doctor_can_take_different_slots_same_day(
    make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()

    r1 = make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="08:00",
    )
    r2 = make_appointment(
        patient_id=p2["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="08:30",
    )
    assert r1.status_code == 201
    assert r2.status_code == 201


# ---------------------------------------------------------------------------
# Patient double-booking, even across different doctors
# ---------------------------------------------------------------------------
def test_patient_double_booking_rejected_across_doctors(
    make_doctor, make_patient, make_appointment,
):
    d1 = make_doctor()
    d2 = make_doctor()
    patient = make_patient()

    r1 = make_appointment(
        patient_id=patient["id"], doctor_id=d1["id"],
        date=TEST_TOMORROW, start_time="09:00",
    )
    assert r1.status_code == 201

    r2 = make_appointment(
        patient_id=patient["id"], doctor_id=d2["id"],
        date=TEST_TOMORROW, start_time="09:00",
    )
    assert r2.status_code == 409
    assert "detail" in r2.json()


# ---------------------------------------------------------------------------
# CANCELLED appointments must release the slot (both doctor and patient side)
# ---------------------------------------------------------------------------
def test_cancelled_doctor_slot_is_released(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()

    r1 = make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="10:00",
    )
    assert r1.status_code == 201
    aid = r1.json()["id"]

    rc = client.patch(
        f"/api/appointments/{aid}",
        json={"status": "CANCELLED"},
        headers=auth_headers,
    )
    assert rc.status_code == 200, rc.text

    r2 = make_appointment(
        patient_id=p2["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="10:00",
    )
    assert r2.status_code == 201, r2.text


def test_cancelled_patient_slot_is_released(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    d1 = make_doctor()
    d2 = make_doctor()
    patient = make_patient()

    r1 = make_appointment(
        patient_id=patient["id"], doctor_id=d1["id"],
        date=TEST_TOMORROW, start_time="11:00",
    )
    assert r1.status_code == 201
    aid = r1.json()["id"]

    rc = client.patch(
        f"/api/appointments/{aid}",
        json={"status": "CANCELLED"},
        headers=auth_headers,
    )
    assert rc.status_code == 200

    r2 = make_appointment(
        patient_id=patient["id"], doctor_id=d2["id"],
        date=TEST_TOMORROW, start_time="11:00",
    )
    assert r2.status_code == 201


# ---------------------------------------------------------------------------
# Slot grid, lunch break and Sundays
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_time", [
    "07:30",  # before opening
    "08:15",  # off-grid
    "12:45",  # gap between morning end and lunch
    "13:00",  # lunch break
    "13:30",  # lunch break
    "16:45",  # gap between afternoon end and close
    "17:00",  # after closing
])
def test_invalid_slot_rejected(make_doctor, make_patient, make_appointment, bad_time):
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time=bad_time,
    )
    assert r.status_code == 400, r.text


def test_sunday_rejected(make_doctor, make_patient, make_appointment):
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_SUNDAY, start_time="08:00",
    )
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# Past date / past time
# ---------------------------------------------------------------------------
def test_past_date_rejected(make_doctor, make_patient, make_appointment):
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_YESTERDAY, start_time="10:00",
    )
    assert r.status_code == 400


def test_past_time_today_rejected(make_doctor, make_patient, make_appointment):
    # Frozen clock is 10:15; a 10:00 slot has already begun.
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="10:00",
    )
    assert r.status_code == 400


def test_future_time_today_accepted(make_doctor, make_patient, make_appointment):
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="10:30",
    )
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------------------
# Inactive doctor or patient
# ---------------------------------------------------------------------------
def test_inactive_doctor_rejected_via_api(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()

    deactivation = {
        "first_name": doctor["first_name"],
        "last_name": doctor["last_name"],
        "license_number": doctor["license_number"],
        "phone": doctor["phone"],
        "email": doctor["email"],
        "specialty_id": doctor["specialty_id"],
        "is_active": False,
    }
    r_upd = client.put(
        f"/api/doctors/{doctor['id']}", json=deactivation, headers=auth_headers,
    )
    assert r_upd.status_code == 200, r_upd.text

    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    )
    assert r.status_code == 400


def test_inactive_patient_rejected_via_api(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()

    deactivation = {
        "national_id": patient["national_id"],
        "first_name": patient["first_name"],
        "last_name": patient["last_name"],
        "birth_date": patient["birth_date"],
        "phone": patient["phone"],
        "email": patient["email"],
        "is_active": False,
    }
    r_upd = client.put(
        f"/api/patients/{patient['id']}", json=deactivation, headers=auth_headers,
    )
    assert r_upd.status_code == 200, r_upd.text

    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:30",
    )
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# DB-level guarantee: raw SQL skips the service layer on purpose, so that
# the partial unique indexes are the only thing standing between the DB and
# a double booking. Two rows with status='CANCELLED' in the same slot are
# allowed because the partial index only applies to status != 'CANCELLED'.
# ---------------------------------------------------------------------------
def test_db_unique_index_blocks_doctor_double_booking(
    make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()

    r1 = make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="12:00",
    )
    assert r1.status_code == 201, r1.text

    with pytest.raises(IntegrityError):
        with SessionLocal() as s:
            s.execute(
                insert(Appointment).values(
                    patient_id=p2["id"],
                    doctor_id=doctor["id"],
                    date=TEST_TOMORROW,
                    start_time=time(12, 0),
                    end_time=time(12, 30),
                    reason="Duplicado directo",
                    status="SCHEDULED",
                    created_at=datetime(2026, 1, 7, 10, 15),
                )
            )
            s.commit()


def test_db_unique_index_blocks_patient_double_booking(
    make_doctor, make_patient, make_appointment,
):
    d1 = make_doctor()
    d2 = make_doctor()
    patient = make_patient()

    r1 = make_appointment(
        patient_id=patient["id"], doctor_id=d1["id"],
        date=TEST_TOMORROW, start_time="14:00",
    )
    assert r1.status_code == 201, r1.text

    with pytest.raises(IntegrityError):
        with SessionLocal() as s:
            s.execute(
                insert(Appointment).values(
                    patient_id=patient["id"],
                    doctor_id=d2["id"],
                    date=TEST_TOMORROW,
                    start_time=time(14, 0),
                    end_time=time(14, 30),
                    reason="Duplicado directo",
                    status="SCHEDULED",
                    created_at=datetime(2026, 1, 7, 10, 15),
                )
            )
            s.commit()


def test_db_partial_index_allows_cancelled_row_in_busy_slot(
    make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()

    r1 = make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="15:00",
    )
    assert r1.status_code == 201

    # Direct CANCELLED row in the same slot must succeed: the partial index
    # only includes rows whose status is not CANCELLED.
    with SessionLocal() as s:
        s.execute(
            insert(Appointment).values(
                patient_id=p2["id"],
                doctor_id=doctor["id"],
                date=TEST_TOMORROW,
                start_time=time(15, 0),
                end_time=time(15, 30),
                reason="Cancelada directa",
                status="CANCELLED",
                created_at=datetime(2026, 1, 7, 10, 15),
            )
        )
        s.commit()


# ---------------------------------------------------------------------------
# Service-level safety net: even if the two pre-checks in
# `create_appointment` miss a conflict (race condition, future refactor,
# hand-crafted request), the partial unique index in SQLite still fires.
# The `except IntegrityError` block in the service must convert that into
# a clean 409 and roll back. See RF-07: "dos registros simultáneos no
# puedan ocupar el mismo turno".
#
# The two pre-checks are monkeypatched to no-ops so the service reaches
# `db.commit()`. The conflicting row is inserted directly via SQL so the
# request body itself is completely valid.
# ---------------------------------------------------------------------------
def test_service_integrity_error_surfaces_as_409(
    client, auth_headers, monkeypatch,
    make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p_blocking = make_patient()
    p_new = make_patient()
    target_date = TEST_TOMORROW
    target_time = time(9, 0)

    with SessionLocal() as s:
        s.execute(
            insert(Appointment).values(
                patient_id=p_blocking["id"],
                doctor_id=doctor["id"],
                date=target_date,
                start_time=target_time,
                end_time=time(9, 30),
                reason="Bloqueante",
                status="SCHEDULED",
                created_at=datetime(2026, 1, 7, 10, 15),
            )
        )
        s.commit()

    # Bypass the pre-checks so `create_appointment` reaches `db.commit()`.
    monkeypatch.setattr(
        appointments_service, "_check_doctor_conflict", lambda *a, **k: None,
    )
    monkeypatch.setattr(
        appointments_service, "_check_patient_conflict", lambda *a, **k: None,
    )

    r = make_appointment(
        patient_id=p_new["id"], doctor_id=doctor["id"],
        date=target_date, start_time="09:00",
    )
    assert r.status_code == 409, r.text
    assert "detail" in r.json()

    # The rollback left only the row we inserted directly, not the API one.
    r_list = client.get(
        "/api/appointments",
        params={"date": target_date.isoformat()},
        headers=auth_headers,
    )
    assert r_list.status_code == 200
    matching = [
        a for a in r_list.json() if a["start_time"].startswith("09:00")
    ]
    assert len(matching) == 1, matching


# ===========================================================================
# Additions requested after the first P1 pass.
# ===========================================================================

# ---------------------------------------------------------------------------
# end_time must always be start_time + SLOT_DURATION_MINUTES (30 min),
# including the last morning slot (12:30 → 13:00) and the last afternoon
# slot (16:30 → 17:00), which touch the lunch break and closing time.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("start", ["08:00", "08:30", "12:30", "14:00", "16:30"])
def test_end_time_is_start_plus_thirty_minutes(
    make_doctor, make_patient, make_appointment, start,
):
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time=start,
    )
    assert r.status_code == 201, r.text

    body = r.json()
    start_t = time.fromisoformat(body["start_time"])
    end_t = time.fromisoformat(body["end_time"])
    expected_end = (
        datetime.combine(date(2000, 1, 1), start_t) + timedelta(minutes=30)
    ).time()
    assert end_t == expected_end


# ---------------------------------------------------------------------------
# Nonexistent references → 404 (design §12: "404 para registros inexistentes")
# ---------------------------------------------------------------------------
def test_nonexistent_patient_returns_404(make_doctor, make_appointment):
    doctor = make_doctor()
    r = make_appointment(
        patient_id=999_999, doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="08:00",
    )
    assert r.status_code == 404
    assert "detail" in r.json()


def test_nonexistent_doctor_returns_404(make_patient, make_appointment):
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=999_999,
        date=TEST_TOMORROW, start_time="08:00",
    )
    assert r.status_code == 404
    assert "detail" in r.json()


# ---------------------------------------------------------------------------
# Reason required: empty and whitespace-only must be rejected with 422
# (Pydantic validation, not a 400 business rule).
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_reason", ["", "   ", "\t\n"])
def test_empty_or_whitespace_reason_rejected(
    make_doctor, make_patient, make_appointment, bad_reason,
):
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="08:00", reason=bad_reason,
    )
    assert r.status_code == 422, r.text
    assert "reason" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Saturday is a business day (counterpart to test_sunday_rejected).
# ---------------------------------------------------------------------------
def test_saturday_accepted(make_doctor, make_patient, make_appointment):
    doctor = make_doctor()
    patient = make_patient()
    r = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_SATURDAY, start_time="08:00",
    )
    assert r.status_code == 201, r.text