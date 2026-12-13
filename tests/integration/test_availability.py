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
TEST_DAY_AFTER = date(2026, 1, 9)   # Friday
TEST_SUNDAY = date(2026, 1, 11)     # Sunday

EXPECTED_START_TIMES = [
    time(8, 0), time(8, 30), time(9, 0), time(9, 30), time(10, 0),
    time(10, 30), time(11, 0), time(11, 30), time(12, 0), time(12, 30),
    time(14, 0), time(14, 30), time(15, 0), time(15, 30), time(16, 0),
    time(16, 30),
]

TODAY_PAST_START_TIMES = {
    time(8, 0), time(8, 30), time(9, 0), time(9, 30), time(10, 0),
}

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

    The outer fixture uses tick=True (see conftest.py) so wall clock moves
    forward between fixture setup and the request; that makes
    `start <= now` and `start < now` indistinguishable for the boundary
    slot. `move_to(..., tick=False)` pins the clock to exactly 10:30:00.000
    for this test, so the mutation `<=` → `<` becomes observable.
    """
    frozen_time.move_to(UTC_1030_GUAYAQUIL, tick=False)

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
# Per-doctor and per-date isolation. These protect against a bug where the
# query filter for `doctor_id` or `date` "leaks" (for example using `<=`
# or `is not` instead of `==`): another doctor's or another date's
# appointments must not appear as occupied slots.
# ---------------------------------------------------------------------------
def test_availability_isolates_appointments_by_doctor(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    """RF-06: availability is per-doctor; another doctor's slot does not leak.

    Doctor A has an appointment at 09:00 and Doctor B at 10:00 on the same
    day. Querying A must show 09:00 busy and 10:00 free; querying B must
    show 09:00 free and 10:00 busy. A leaking `doctor_id` filter (e.g.
    `<=`, `>=`, `is not`) would cross-contaminate the two schedules.
    """
    doctor_a = make_doctor(first_name="DocA")
    doctor_b = make_doctor(first_name="DocB")
    patient_a = make_patient()
    patient_b = make_patient()

    r_a = make_appointment(
        patient_id=patient_a["id"], doctor_id=doctor_a["id"],
        date=TEST_TOMORROW, start_time="09:00",
    )
    assert r_a.status_code == 201, r_a.text
    appt_a_id = r_a.json()["id"]

    r_b = make_appointment(
        patient_id=patient_b["id"], doctor_id=doctor_b["id"],
        date=TEST_TOMORROW, start_time="10:00",
    )
    assert r_b.status_code == 201, r_b.text
    appt_b_id = r_b.json()["id"]

    # Doctor A: 09:00 busy (A's), 10:00 free.
    resp_a = _get_availability(client, auth_headers, doctor_a["id"], TEST_TOMORROW)
    assert resp_a.status_code == 200
    slots_a = _slots_by_start(resp_a.json())
    assert slots_a[time(9, 0)]["available"] is False
    assert slots_a[time(9, 0)]["appointment_id"] == appt_a_id
    assert slots_a[time(10, 0)]["available"] is True
    assert slots_a[time(10, 0)]["appointment_id"] is None

    # Doctor B: 09:00 free, 10:00 busy (B's).
    resp_b = _get_availability(client, auth_headers, doctor_b["id"], TEST_TOMORROW)
    assert resp_b.status_code == 200
    slots_b = _slots_by_start(resp_b.json())
    assert slots_b[time(9, 0)]["available"] is True
    assert slots_b[time(9, 0)]["appointment_id"] is None
    assert slots_b[time(10, 0)]["available"] is False
    assert slots_b[time(10, 0)]["appointment_id"] == appt_b_id


def test_availability_isolates_appointments_by_date(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    """RF-06: availability is per-date; another date's slot does not leak.

    One doctor with 09:00 on Thursday and 10:00 on Friday. Querying Thursday
    must show 09:00 busy and 10:00 free; querying Friday must show 09:00
    free and 10:00 busy. A leaking `date` filter (e.g. `<=`, `>=`,
    `is not`) would cross-contaminate the two days.
    """
    doctor = make_doctor()
    patient_x = make_patient()
    patient_y = make_patient()

    r_x = make_appointment(
        patient_id=patient_x["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="09:00",
    )
    assert r_x.status_code == 201, r_x.text
    appt_x_id = r_x.json()["id"]

    r_y = make_appointment(
        patient_id=patient_y["id"], doctor_id=doctor["id"],
        date=TEST_DAY_AFTER, start_time="10:00",
    )
    assert r_y.status_code == 201, r_y.text
    appt_y_id = r_y.json()["id"]

    # Thursday: 09:00 busy (X's), 10:00 free.
    resp_x = _get_availability(client, auth_headers, doctor["id"], TEST_TOMORROW)
    assert resp_x.status_code == 200
    slots_x = _slots_by_start(resp_x.json())
    assert slots_x[time(9, 0)]["available"] is False
    assert slots_x[time(9, 0)]["appointment_id"] == appt_x_id
    assert slots_x[time(10, 0)]["available"] is True
    assert slots_x[time(10, 0)]["appointment_id"] is None

    # Friday: 09:00 free, 10:00 busy (Y's).
    resp_y = _get_availability(client, auth_headers, doctor["id"], TEST_DAY_AFTER)
    assert resp_y.status_code == 200
    slots_y = _slots_by_start(resp_y.json())
    assert slots_y[time(9, 0)]["available"] is True
    assert slots_y[time(9, 0)]["appointment_id"] is None
    assert slots_y[time(10, 0)]["available"] is False
    assert slots_y[time(10, 0)]["appointment_id"] == appt_y_id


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