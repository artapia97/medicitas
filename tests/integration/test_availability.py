"""P2: doctor availability (RF-06).

Frozen clock in tests/conftest.py: Wednesday 2026-01-07 10:15 America/Guayaquil.
Slot grid: 08:00-12:30 (10 slots) and 14:00-16:30 (6 slots) = 16 total.
Lunch break 13:00-14:00. Sunday is not a business day.
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone

import pytest

TEST_TODAY = date(2026, 1, 7)       # Wednesday (frozen "today")
TEST_YESTERDAY = date(2026, 1, 6)   # Tuesday
TEST_TOMORROW = date(2026, 1, 8)    # Thursday
TEST_SUNDAY = date(2026, 1, 11)     # Sunday

EXPECTED_START_TIMES = [
    time(8, 0), time(8, 30), time(9, 0), time(9, 30), time(10, 0),
    time(10, 30), time(11, 0), time(11, 30), time(12, 0), time(12, 30),
    time(14, 0), time(14, 30), time(15, 0), time(15, 30), time(16, 0),
    time(16, 30),
]

# At the frozen anchor 10:15, these slots have start_time <= now.
TODAY_PAST_START_TIMES = {
    time(8, 0), time(8, 30), time(9, 0), time(9, 30), time(10, 0),
}

# Guayaquil is UTC-5 (no DST), so 10:30 local = 15:30 UTC, 10:45 local = 15:45 UTC.
#
# IMPORTANT: never move the frozen clock BACKWARD after `auth_headers` has
# been resolved. PyJWT (>= 2.10) rejects tokens whose `iat` claim is in the
# future, and moving back from the 10:15 anchor to 10:00 makes the already
# issued token "issued in the future", triggering a 401. Move forward to
# the next slot boundary instead.
UTC_1030_GUAYAQUIL = datetime(2026, 1, 7, 15, 30, tzinfo=timezone.utc)
UTC_1045_GUAYAQUIL = datetime(2026, 1, 7, 15, 45, tzinfo=timezone.utc)


def _get_availability(client, auth_headers, doctor_id, target_date):
    return client.get(
        f"/api/doctors/{doctor_id}/availability",
        params={"date": target_date.isoformat()},
        headers=auth_headers,
    )


def _slots_by_start(payload):
    return {time.fromisoformat(s["start_time"]): s for s in payload}


# ---------------------------------------------------------------------------
# Grid, lunch break, Sunday
# ---------------------------------------------------------------------------
def test_availability_returns_exact_slot_grid(client, auth_headers, make_doctor):
    doctor = make_doctor()
    r = _get_availability(client, auth_headers, doctor["id"], TEST_TOMORROW)
    assert r.status_code == 200, r.text

    payload = r.json()
    assert len(payload) == 16

    starts = [time.fromisoformat(s["start_time"]) for s in payload]
    assert starts == EXPECTED_START_TIMES

    for slot in payload:
        start_t = time.fromisoformat(slot["start_time"])
        end_t = time.fromisoformat(slot["end_time"])
        expected_end = (
            datetime.combine(date(2000, 1, 1), start_t)
            .replace(microsecond=0)
        )
        from datetime import timedelta
        expected_end = (expected_end + timedelta(minutes=30)).time()
        assert end_t == expected_end, slot
        assert slot["available"] is True
        assert slot["appointment_id"] is None
        assert slot["status"] is None


def test_availability_has_no_lunch_slots(client, auth_headers, make_doctor):
    doctor = make_doctor()
    r = _get_availability(client, auth_headers, doctor["id"], TEST_TOMORROW)
    assert r.status_code == 200

    lunch_start = time(13, 0)
    lunch_end = time(14, 0)
    for slot in r.json():
        s = time.fromisoformat(slot["start_time"])
        assert not (lunch_start <= s < lunch_end), (
            f"Slot {s} falls inside the lunch break"
        )


def test_availability_sunday_returns_empty(client, auth_headers, make_doctor):
    doctor = make_doctor()
    r = _get_availability(client, auth_headers, doctor["id"], TEST_SUNDAY)
    assert r.status_code == 200
    assert r.json() == []


# ---------------------------------------------------------------------------
# Past date and elapsed slots of today
# ---------------------------------------------------------------------------
def test_availability_past_date_all_unavailable(
    client, auth_headers, make_doctor,
):
    doctor = make_doctor()
    r = _get_availability(client, auth_headers, doctor["id"], TEST_YESTERDAY)
    assert r.status_code == 200

    payload = r.json()
    assert len(payload) == 16
    for slot in payload:
        assert slot["available"] is False, slot


def test_availability_today_past_slots_marked_unavailable(
    client, auth_headers, make_doctor,
):
    doctor = make_doctor()
    r = _get_availability(client, auth_headers, doctor["id"], TEST_TODAY)
    assert r.status_code == 200

    slots = _slots_by_start(r.json())
    assert len(slots) == 16

    for past_t in TODAY_PAST_START_TIMES:
        assert slots[past_t]["available"] is False, past_t

    # A future slot with no appointment stays available.
    future = slots[time(10, 30)]
    assert future["available"] is True
    assert future["appointment_id"] is None
    assert future["status"] is None


def test_availability_slot_starting_now_is_unavailable(
    client, auth_headers, frozen_time, make_doctor,
):
    """A slot whose start_time is exactly `now` counts as elapsed (RF-06).

    We jump forward to the 10:30 boundary (not back to 10:00) so the token
    issued at the 10:15 anchor keeps its `iat` in the past; see the module
    comment above for the PyJWT `iat`-in-the-future caveat.
    """
    frozen_time.move_to(UTC_1030_GUAYAQUIL)  # 10:30 Guayaquil

    doctor = make_doctor()
    r = _get_availability(client, auth_headers, doctor["id"], TEST_TODAY)
    assert r.status_code == 200

    slots = _slots_by_start(r.json())
    assert slots[time(10, 30)]["available"] is False
    assert slots[time(11, 0)]["available"] is True


# ---------------------------------------------------------------------------
# Occupied slots (any status other than CANCELLED)
# ---------------------------------------------------------------------------
def test_availability_busy_slot_shows_status(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()
    r_create = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    )
    assert r_create.status_code == 201, r_create.text
    appt = r_create.json()

    r = _get_availability(client, auth_headers, doctor["id"], TEST_TOMORROW)
    assert r.status_code == 200

    slot = _slots_by_start(r.json())[time(11, 0)]
    assert slot["available"] is False
    assert slot["appointment_id"] == appt["id"]
    assert slot["status"] == "SCHEDULED"


def test_availability_today_booked_future_slot_shows_busy(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    """Future slot of today with a non-cancelled appointment is busy."""
    doctor = make_doctor()
    patient = make_patient()
    r_create = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:00",
    )
    assert r_create.status_code == 201
    appt = r_create.json()

    r = _get_availability(client, auth_headers, doctor["id"], TEST_TODAY)
    slot = _slots_by_start(r.json())[time(11, 0)]
    assert slot["available"] is False
    assert slot["appointment_id"] == appt["id"]
    assert slot["status"] == "SCHEDULED"


def test_availability_cancelled_appointment_releases_slot(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()
    r_create = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:30",
    )
    assert r_create.status_code == 201
    appt_id = r_create.json()["id"]

    r_cancel = client.patch(
        f"/api/appointments/{appt_id}",
        json={"status": "CANCELLED"},
        headers=auth_headers,
    )
    assert r_cancel.status_code == 200

    r = _get_availability(client, auth_headers, doctor["id"], TEST_TOMORROW)
    slot = _slots_by_start(r.json())[time(11, 30)]
    assert slot["available"] is True
    assert slot["appointment_id"] is None
    assert slot["status"] is None


@pytest.mark.parametrize("terminal_status", ["ATTENDED", "NO_SHOW"])
def test_availability_non_cancelled_terminal_status_occupies_slot(
    client, auth_headers, frozen_time,
    make_doctor, make_patient, make_appointment, terminal_status,
):
    """ATTENDED and NO_SHOW both keep the slot busy (RF-06)."""
    doctor = make_doctor()
    patient = make_patient()
    r_create = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="10:30",
    )
    assert r_create.status_code == 201
    appt_id = r_create.json()["id"]

    # Forward move: after 10:30 so ATTENDED/NO_SHOW is legal, and the
    # token's iat (10:15) stays in the past.
    frozen_time.move_to(UTC_1045_GUAYAQUIL)

    r_upd = client.patch(
        f"/api/appointments/{appt_id}",
        json={"status": terminal_status},
        headers=auth_headers,
    )
    assert r_upd.status_code == 200, r_upd.text

    r = _get_availability(client, auth_headers, doctor["id"], TEST_TODAY)
    slot = _slots_by_start(r.json())[time(10, 30)]
    assert slot["available"] is False
    assert slot["appointment_id"] == appt_id
    assert slot["status"] == terminal_status


def test_availability_past_scheduled_appointment_still_shows_busy(
    client, auth_headers, frozen_time,
    make_doctor, make_patient, make_appointment,
):
    """A SCHEDULED appointment whose slot has passed is still reported busy."""
    doctor = make_doctor()
    patient = make_patient()
    r_create = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="10:30",
    )
    assert r_create.status_code == 201
    appt_id = r_create.json()["id"]

    # Forward move: past 10:30 without touching the appointment.
    frozen_time.move_to(UTC_1045_GUAYAQUIL)

    r = _get_availability(client, auth_headers, doctor["id"], TEST_TODAY)
    slot = _slots_by_start(r.json())[time(10, 30)]
    assert slot["available"] is False
    assert slot["appointment_id"] == appt_id
    assert slot["status"] == "SCHEDULED"


# ---------------------------------------------------------------------------
# Inactive / nonexistent doctor
# ---------------------------------------------------------------------------
def test_availability_inactive_doctor_returns_400(
    client, auth_headers, make_doctor,
):
    doctor = make_doctor()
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

    r = _get_availability(client, auth_headers, doctor["id"], TEST_TOMORROW)
    assert r.status_code == 400


def test_availability_nonexistent_doctor_returns_404(client, auth_headers):
    r = _get_availability(client, auth_headers, 999_999, TEST_TOMORROW)
    assert r.status_code == 404
    assert "detail" in r.json()