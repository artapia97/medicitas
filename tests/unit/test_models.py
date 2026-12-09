"""Unit tests for app.models: normalize_name and Appointment transitions.

No HTTP, no DB. `Appointment` instances are built in memory and their
status methods exercised directly.

Note on SQLAlchemy defaults: `status` and `created_at` declare `default=`
at the column level, which is only applied at INSERT time. To keep these
tests honest about what the transition methods do, the factory passes
`status` explicitly and leaves `created_at` unset (the transitions never
touch it).
"""
from __future__ import annotations

from datetime import date, time

import pytest

from app.models import Appointment, AppointmentStatus, normalize_name


# ---------------------------------------------------------------------------
# normalize_name
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [
    ("Medicina General", "medicina general"),
    ("Pediatría", "pediatria"),         # tilde removed
    ("Odontología", "odontologia"),
    ("MEDICINA", "medicina"),           # lowercased
    ("  Cardiología  ", "cardiologia"), # trimmed
    ("España", "espana"),               # Ñ decomposes to N + combining tilde
    ("Ándrés", "andres"),               # multiple accents
    ("Ginecología", "ginecologia"),
    ("Psicología", "psicologia"),
    ("", ""),
    ("   ", ""),
])
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


def test_normalize_name_is_idempotent():
    once = normalize_name("Pediatría")
    twice = normalize_name(once)
    assert once == twice


def test_normalize_name_collapses_equivalent_variants():
    """All input variants map to a single key, as the design requires."""
    variants = ["Pediatría", "pediatria", "PEDIATRÍA", "  pediatria  ", "PediatrÍa"]
    assert len({normalize_name(v) for v in variants}) == 1


# ---------------------------------------------------------------------------
# Appointment status transitions
# ---------------------------------------------------------------------------
def _make_appointment(status: str = AppointmentStatus.SCHEDULED.value) -> Appointment:
    """Build an unsaved Appointment with every required column set.

    `Appointment` is a SQLAlchemy declarative class; instantiating without a
    session is fine. Column defaults (`status`, `created_at`) only kick in
    at flush time, which we never trigger here, so we pass `status`
    explicitly.
    """
    return Appointment(
        patient_id=1,
        doctor_id=1,
        date=date(2026, 1, 7),
        start_time=time(11, 0),
        end_time=time(11, 30),
        reason="Razón de prueba",
        status=status,
    )


# Allowed transitions from SCHEDULED ---------------------------------------
def test_scheduled_to_cancelled():
    appt = _make_appointment()
    appt.cancel()
    assert appt.status == AppointmentStatus.CANCELLED.value


def test_scheduled_to_attended():
    appt = _make_appointment()
    appt.mark_attended()
    assert appt.status == AppointmentStatus.ATTENDED.value


def test_scheduled_to_no_show():
    appt = _make_appointment()
    appt.mark_no_show()
    assert appt.status == AppointmentStatus.NO_SHOW.value


# Terminal states reject every action --------------------------------------
@pytest.mark.parametrize("terminal", [
    AppointmentStatus.CANCELLED.value,
    AppointmentStatus.ATTENDED.value,
    AppointmentStatus.NO_SHOW.value,
])
@pytest.mark.parametrize("action", ["cancel", "mark_attended", "mark_no_show"])
def test_terminal_status_rejects_any_action(terminal, action):
    appt = _make_appointment(status=terminal)
    with pytest.raises(ValueError):
        getattr(appt, action)()


@pytest.mark.parametrize("terminal", [
    AppointmentStatus.CANCELLED.value,
    AppointmentStatus.ATTENDED.value,
    AppointmentStatus.NO_SHOW.value,
])
def test_error_message_mentions_current_status(terminal):
    appt = _make_appointment(status=terminal)
    with pytest.raises(ValueError, match=terminal):
        appt.cancel()


@pytest.mark.parametrize("action, verb", [
    ("cancel", "cancelar"),
    ("mark_attended", "marcar como ATTENDED"),
    ("mark_no_show", "marcar como NO_SHOW"),
])
def test_error_message_mentions_action(action, verb):
    appt = _make_appointment(status=AppointmentStatus.CANCELLED.value)
    with pytest.raises(ValueError, match=verb):
        getattr(appt, action)()


def test_rejected_transition_does_not_change_status():
    """A ValueError must leave the instance untouched."""
    appt = _make_appointment(status=AppointmentStatus.ATTENDED.value)
    with pytest.raises(ValueError):
        appt.mark_no_show()
    assert appt.status == AppointmentStatus.ATTENDED.value


# Storage form --------------------------------------------------------------
def test_transitions_assign_plain_string_value():
    """Model stores the string value, not the enum member.

    The service compares `appointment.status != AppointmentStatus.CANCELLED.value`,
    which is only reliable if the stored value is a plain str. An enum
    member is also a str (subclass) but `str(AppointmentStatus.X)` produces
    "AppointmentStatus.X", not the underlying value. Asserting the exact
    type catches a refactor that drops `.value`.
    """
    appt = _make_appointment()
    appt.cancel()
    assert type(appt.status) is str
    assert appt.status == "CANCELLED"


# AppointmentStatus enum ---------------------------------------------------
def test_status_enum_values_are_uppercase_strings():
    assert AppointmentStatus.SCHEDULED.value == "SCHEDULED"
    assert AppointmentStatus.CANCELLED.value == "CANCELLED"
    assert AppointmentStatus.ATTENDED.value == "ATTENDED"
    assert AppointmentStatus.NO_SHOW.value == "NO_SHOW"


def test_status_enum_is_str_subclass():
    """`class AppointmentStatus(str, enum.Enum)` enables `==` against str."""
    assert AppointmentStatus.SCHEDULED == "SCHEDULED"
    assert isinstance(AppointmentStatus.SCHEDULED, str)