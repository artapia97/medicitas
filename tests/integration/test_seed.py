"""RNF-03: persistence and sample data.

- Admin created on startup if missing, from config.
- Admin not duplicated on subsequent startups.
- Sample data (4 specialties, 4 doctors, 5 patients, some appointments)
  loaded only when LOAD_SAMPLE_DATA is true and the business tables are
  empty; not loaded when the flag is false.
- Restart does not duplicate the data.

Frozen clock at 2026-01-07 10:15 Guayaquil drives the seed logic that
distinguishes "past today" vs "future today" slots.
"""
from __future__ import annotations

from datetime import date, time

import pytest
from sqlalchemy import select

from app.config import BUSINESS_DAYS, SLOT_DURATION_MINUTES, settings
from app.database import SessionLocal
from app.models import (
    Admin,
    Appointment,
    AppointmentStatus,
    Doctor,
    Patient,
    Specialty,
)
from app.seed import seed_database
from app.services.slots import add_minutes, business_slots

TEST_TODAY = date(2026, 1, 7)      # Wednesday
FROZEN_NOW = time(10, 15)


@pytest.fixture
def loaded_sample_data(client, monkeypatch):
    """Enable LOAD_SAMPLE_DATA and populate business tables for this test.

    `client` guarantees `reset_db` ran, so the business tables start empty
    and the admin exists (LOAD_SAMPLE_DATA=false at that point).
    """
    monkeypatch.setattr(settings, "load_sample_data", True)
    seed_database()
    # No teardown: reset_db drops tables at the start of the next test.


# ===========================================================================
# Admin bootstrap
# ===========================================================================
def test_admin_exists_after_startup(client):
    with SessionLocal() as s:
        admins = s.scalars(select(Admin)).all()
    assert len(admins) == 1


def test_admin_username_and_full_name_match_config(client):
    with SessionLocal() as s:
        admin = s.scalar(select(Admin))
    assert admin is not None
    assert admin.username == settings.admin_username
    assert admin.full_name == settings.admin_full_name


def test_admin_password_is_hashed_not_plaintext(client):
    """RNF-01 spillover: seeded admin must not store the raw password."""
    with SessionLocal() as s:
        admin = s.scalar(select(Admin))
    assert admin is not None
    assert admin.password_hash != settings.admin_password
    assert admin.password_hash.startswith("$2")  # bcrypt prefix


def test_admin_recreated_if_missing(client):
    with SessionLocal() as s:
        s.query(Admin).delete()
        s.commit()

    seed_database()

    with SessionLocal() as s:
        assert s.scalar(select(Admin)) is not None


def test_admin_not_duplicated_on_repeated_seed(client):
    # reset_db already seeded once; call seed twice more.
    seed_database()
    seed_database()
    with SessionLocal() as s:
        assert s.query(Admin).count() == 1


# ===========================================================================
# Sample data gating on LOAD_SAMPLE_DATA
# ===========================================================================
def test_sample_data_not_loaded_when_flag_false(client):
    """Default test config has LOAD_SAMPLE_DATA=false."""
    with SessionLocal() as s:
        assert s.query(Specialty).count() == 0
        assert s.query(Doctor).count() == 0
        assert s.query(Patient).count() == 0
        assert s.query(Appointment).count() == 0


def test_sample_data_loaded_when_flag_true(loaded_sample_data):
    with SessionLocal() as s:
        assert s.query(Specialty).count() == 4
        assert s.query(Doctor).count() == 4
        assert s.query(Patient).count() == 5
        assert s.query(Appointment).count() > 0


def test_sample_data_not_duplicated_on_restart(loaded_sample_data):
    with SessionLocal() as s:
        initial = {
            "specialties": s.query(Specialty).count(),
            "doctors": s.query(Doctor).count(),
            "patients": s.query(Patient).count(),
            "appointments": s.query(Appointment).count(),
        }

    # Simulate two additional startups.
    seed_database()
    seed_database()

    with SessionLocal() as s:
        assert s.query(Specialty).count() == initial["specialties"]
        assert s.query(Doctor).count() == initial["doctors"]
        assert s.query(Patient).count() == initial["patients"]
        assert s.query(Appointment).count() == initial["appointments"]


# ===========================================================================
# Coherence of the sample data
# ===========================================================================
def test_sample_data_doctors_assigned_to_specialty(loaded_sample_data):
    with SessionLocal() as s:
        for d in s.query(Doctor).all():
            assert d.specialty_id is not None
            assert d.specialty is not None
            assert d.specialty.id == d.specialty_id


def test_sample_data_doctors_active(loaded_sample_data):
    with SessionLocal() as s:
        for d in s.query(Doctor).all():
            assert d.is_active is True


def test_sample_data_patients_active(loaded_sample_data):
    with SessionLocal() as s:
        for p in s.query(Patient).all():
            assert p.is_active is True


def test_sample_data_appointments_all_scheduled(loaded_sample_data):
    with SessionLocal() as s:
        for a in s.query(Appointment).all():
            assert a.status == AppointmentStatus.SCHEDULED.value


def test_sample_data_appointments_on_valid_business_slots(loaded_sample_data):
    valid_starts = set(business_slots())
    with SessionLocal() as s:
        for a in s.query(Appointment).all():
            assert a.date.weekday() in BUSINESS_DAYS, a
            assert a.start_time in valid_starts, a
            assert a.end_time == add_minutes(a.start_time, SLOT_DURATION_MINUTES)


def test_sample_data_includes_today_and_future_appointments(loaded_sample_data):
    """Design: 'algunas en horas ya transcurridas, y otras en los días siguientes'."""
    with SessionLocal() as s:
        appointments = s.query(Appointment).all()

    today_appts = [a for a in appointments if a.date == TEST_TODAY]
    future_appts = [a for a in appointments if a.date > TEST_TODAY]
    past_today = [a for a in today_appts if a.start_time <= FROZEN_NOW]

    assert len(today_appts) > 0, "expected at least one appointment today"
    assert len(future_appts) > 0, "expected at least one appointment in the future"
    assert len(past_today) > 0, "expected at least one past slot today"


# ===========================================================================
# Persistence
# ===========================================================================
def test_data_persists_in_sqlite_file(loaded_sample_data):
    """RNF-03: SQLite file holds the data and survives engine connections."""
    assert settings.database_path.exists()
    assert settings.database_path.stat().st_size > 0

    # A fresh session opened against the same engine sees the persisted rows.
    with SessionLocal() as s:
        assert s.query(Specialty).count() == 4
        assert s.query(Doctor).count() == 4
        assert s.query(Patient).count() == 5
        assert s.query(Appointment).count() > 0