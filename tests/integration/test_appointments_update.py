"""P4: appointment state transitions and notes (RF-09).

Frozen clock at 10:15 Guayaquil; the slot 10:30 today is "future" at that
moment. Moving forward to 10:45 is safe (never backward - see module note
in test_availability.py about PyJWT rejecting future `iat`).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

TEST_TODAY = date(2026, 1, 7)      # Wednesday, frozen at 10:15
TEST_TOMORROW = date(2026, 1, 8)   # Thursday
TODAY_LATER_SLOT = "10:30"         # future at 10:15, already started at 10:45

UTC_1045_GUAYAQUIL = datetime(2026, 1, 7, 15, 45, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _create(client, auth_headers, doctor, patient, *, start="11:00", date_=TEST_TOMORROW):
    """Create a SCHEDULED appointment via the API and return its id."""
    payload = {
        "patient_id": patient["id"],
        "doctor_id": doctor["id"],
        "date": date_ if isinstance(date_, str) else date_.isoformat(),
        "start_time": start,
        "reason": "Consulta de prueba",
    }
    r = client.post("/api/appointments", json=payload, headers=auth_headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _patch(client, auth_headers, appointment_id, body):
    return client.patch(
        f"/api/appointments/{appointment_id}", json=body, headers=auth_headers,
    )


def _get_appointment(client, auth_headers, appointment_id):
    """Fetch a single appointment through the list endpoint.

    The API has no GET /appointments/{id}; the list is small per test (fresh
    DB via `reset_db`) so filtering client-side by id is cheap and keeps
    the test independent of the query parameters the list supports.
    """
    r = client.get("/api/appointments", headers=auth_headers)
    assert r.status_code == 200, r.text
    for item in r.json():
        if item["id"] == appointment_id:
            return item
    raise AssertionError(f"Appointment {appointment_id} not found in list")


def _create_in_terminal_state(
    client, auth_headers, frozen_time, doctor, patient, state
):
    """Create an appointment whose current status is `state` (terminal)."""
    aid = _create(
        client, auth_headers, doctor, patient,
        start=TODAY_LATER_SLOT, date_=TEST_TODAY,
    )
    # Move forward past the slot start so ATTENDED / NO_SHOW are legal.
    frozen_time.move_to(UTC_1045_GUAYAQUIL)
    r = _patch(client, auth_headers, aid, {"status": state})
    assert r.status_code == 200, r.text
    return aid


# ---------------------------------------------------------------------------
# SCHEDULED -> allowed transitions
# ---------------------------------------------------------------------------
def test_scheduled_to_cancelled_future_allowed(
    client, auth_headers, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(client, auth_headers, doctor, patient, start="11:00")

    r = _patch(client, auth_headers, aid, {"status": "CANCELLED"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CANCELLED"


def test_scheduled_to_cancelled_past_still_allowed(
    client, auth_headers, frozen_time, make_doctor, make_patient,
):
    """Cancelling a SCHEDULED appointment whose hour has passed is allowed."""
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(
        client, auth_headers, doctor, patient,
        start=TODAY_LATER_SLOT, date_=TEST_TODAY,
    )
    frozen_time.move_to(UTC_1045_GUAYAQUIL)

    r = _patch(client, auth_headers, aid, {"status": "CANCELLED"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CANCELLED"


def test_scheduled_to_attended_after_start_allowed(
    client, auth_headers, frozen_time, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(
        client, auth_headers, doctor, patient,
        start=TODAY_LATER_SLOT, date_=TEST_TODAY,
    )
    frozen_time.move_to(UTC_1045_GUAYAQUIL)

    r = _patch(client, auth_headers, aid, {"status": "ATTENDED"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ATTENDED"


def test_scheduled_to_no_show_after_start_allowed(
    client, auth_headers, frozen_time, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(
        client, auth_headers, doctor, patient,
        start=TODAY_LATER_SLOT, date_=TEST_TODAY,
    )
    frozen_time.move_to(UTC_1045_GUAYAQUIL)

    r = _patch(client, auth_headers, aid, {"status": "NO_SHOW"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "NO_SHOW"


# ---------------------------------------------------------------------------
# ATTENDED / NO_SHOW before start time -> 400, and the appointment must NOT
# have been persisted with the rejected status.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("target", ["ATTENDED", "NO_SHOW"])
def test_attended_no_show_before_start_rejected(
    client, auth_headers, make_doctor, make_patient, target,
):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(
        client, auth_headers, doctor, patient,
        start=TODAY_LATER_SLOT, date_=TEST_TODAY,
    )
    # Clock still at 10:15, the 10:30 slot hasn't started.
    r = _patch(client, auth_headers, aid, {"status": target})
    assert r.status_code == 400
    detail = r.json()["detail"].lower()
    assert "hora" in detail or "inicio" in detail

    # A 400 that commits anyway would be a silent bug; verify via the API.
    current = _get_appointment(client, auth_headers, aid)
    assert current["status"] == "SCHEDULED"
    assert current["notes"] is None


# ---------------------------------------------------------------------------
# Same status -> 200, no change
# ---------------------------------------------------------------------------
def test_same_status_accepted_without_change(
    client, auth_headers, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(client, auth_headers, doctor, patient, start="11:00")

    r = _patch(client, auth_headers, aid, {"status": "SCHEDULED"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SCHEDULED"


# ---------------------------------------------------------------------------
# Terminal states reject any transition (except same -> same, skipped),
# and the persisted status must remain the original terminal one.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("terminal", ["CANCELLED", "ATTENDED", "NO_SHOW"])
@pytest.mark.parametrize("target", ["CANCELLED", "ATTENDED", "NO_SHOW", "SCHEDULED"])
def test_terminal_state_rejects_any_transition(
    client, auth_headers, frozen_time, make_doctor, make_patient,
    terminal, target,
):
    if terminal == target:
        pytest.skip("same-status is accepted; covered by test_same_status_*")

    doctor = make_doctor()
    patient = make_patient()
    aid = _create_in_terminal_state(
        client, auth_headers, frozen_time, doctor, patient, terminal,
    )

    r = _patch(client, auth_headers, aid, {"status": target})
    assert r.status_code == 400, r.text

    # The appointment must remain in its original terminal status.
    current = _get_appointment(client, auth_headers, aid)
    assert current["status"] == terminal
    assert current["notes"] is None


# ---------------------------------------------------------------------------
# Notes: editable in every state (RF-09: "en cualquier estado")
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("state", ["SCHEDULED", "CANCELLED", "ATTENDED", "NO_SHOW"])
def test_notes_updatable_in_any_state(
    client, auth_headers, frozen_time, make_doctor, make_patient, state,
):
    doctor = make_doctor()
    patient = make_patient()
    if state == "SCHEDULED":
        aid = _create(client, auth_headers, doctor, patient, start="11:00")
    else:
        aid = _create_in_terminal_state(
            client, auth_headers, frozen_time, doctor, patient, state,
        )

    r = _patch(client, auth_headers, aid, {"notes": f"nota en {state}"})
    assert r.status_code == 200, r.text
    assert r.json()["notes"] == f"nota en {state}"
    assert r.json()["status"] == state


def test_notes_can_be_cleared(client, auth_headers, make_doctor, make_patient):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(client, auth_headers, doctor, patient, start="11:00")

    r1 = _patch(client, auth_headers, aid, {"notes": "texto"})
    assert r1.status_code == 200
    assert r1.json()["notes"] == "texto"

    r2 = _patch(client, auth_headers, aid, {"notes": None})
    assert r2.status_code == 200
    assert r2.json()["notes"] is None


def test_status_and_notes_updated_together(
    client, auth_headers, frozen_time, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(
        client, auth_headers, doctor, patient,
        start=TODAY_LATER_SLOT, date_=TEST_TODAY,
    )
    frozen_time.move_to(UTC_1045_GUAYAQUIL)

    r = _patch(
        client, auth_headers, aid,
        {"status": "ATTENDED", "notes": "Paciente atendido"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ATTENDED"
    assert body["notes"] == "Paciente atendido"


# ---------------------------------------------------------------------------
# Immutable fields: reason, date, doctor, patient cannot change via PATCH
# ---------------------------------------------------------------------------
def test_reason_cannot_be_changed(
    client, auth_headers, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    payload = {
        "patient_id": patient["id"],
        "doctor_id": doctor["id"],
        "date": TEST_TOMORROW.isoformat(),
        "start_time": "11:00",
        "reason": "Motivo original",
    }
    r = client.post("/api/appointments", json=payload, headers=auth_headers)
    assert r.status_code == 201, r.text
    aid = r.json()["id"]

    # `reason` is not a declared field of AppointmentUpdate, so it is ignored.
    r2 = _patch(
        client, auth_headers, aid,
        {"notes": "nota", "reason": "Motivo modificado"},
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["notes"] == "nota"
    assert body["reason"] == "Motivo original"


def test_date_doctor_patient_cannot_be_changed(
    client, auth_headers, make_doctor, make_patient,
):
    doctor = make_doctor()
    other_doctor = make_doctor()
    patient = make_patient()
    other_patient = make_patient()

    payload = {
        "patient_id": patient["id"],
        "doctor_id": doctor["id"],
        "date": TEST_TOMORROW.isoformat(),
        "start_time": "11:00",
        "reason": "Original",
    }
    r = client.post("/api/appointments", json=payload, headers=auth_headers)
    aid = r.json()["id"]

    r2 = _patch(
        client, auth_headers, aid,
        {
            "notes": "tocado",
            "date": "2030-01-02",
            "doctor_id": other_doctor["id"],
            "patient_id": other_patient["id"],
        },
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["date"] == TEST_TOMORROW.isoformat()
    assert body["doctor_id"] == doctor["id"]
    assert body["patient_id"] == patient["id"]


def test_patch_with_only_unknown_fields_returns_422(
    client, auth_headers, make_doctor, make_patient,
):
    """Sending only undeclared fields leaves model_fields_set empty -> 422."""
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(client, auth_headers, doctor, patient, start="11:00")

    r = _patch(client, auth_headers, aid, {"reason": "Nuevo motivo"})
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# Empty payload -> 422
# ---------------------------------------------------------------------------
def test_empty_payload_returns_422(
    client, auth_headers, make_doctor, make_patient,
):
    doctor = make_doctor()
    patient = make_patient()
    aid = _create(client, auth_headers, doctor, patient, start="11:00")

    r = _patch(client, auth_headers, aid, {})
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Nonexistent appointment -> 404
# ---------------------------------------------------------------------------
def test_nonexistent_appointment_returns_404(client, auth_headers):
    r = _patch(client, auth_headers, 999_999, {"status": "CANCELLED"})
    assert r.status_code == 404
    assert "detail" in r.json()