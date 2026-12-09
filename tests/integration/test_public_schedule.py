"""P5: public schedule (RF-10).

Restricted to the internal network; no sensitive data; only SCHEDULED
appointments for the selected date (today by default); ordered by
start_time; end_time = start_time + 30 min.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

TEST_TODAY = date(2026, 1, 7)      # Wednesday (frozen at 10:15 Guayaquil)
TEST_TOMORROW = date(2026, 1, 8)   # Thursday


# ===========================================================================
# Network restriction (RF-10 + RNF-02)
# ===========================================================================
INTERNAL_IPS = [
    "127.0.0.1",         # IPv4 loopback
    "::1",               # IPv6 loopback
    "10.1.2.3",          # 10.0.0.0/8
    "172.20.0.1",        # 172.16.0.0/12
    "192.168.1.10",      # 192.168.0.0/16
    "::ffff:127.0.0.1",  # IPv4-mapped IPv6 loopback
]


@pytest.mark.parametrize("ip", INTERNAL_IPS)
def test_internal_ips_allowed(client_factory, ip):
    with client_factory(ip, 12345) as c:
        r = c.get("/api/public-schedule")
    assert r.status_code == 200, f"{ip}: {r.text}"


EXTERNAL_IPS = ["8.8.8.8", "1.1.1.1", "203.0.113.5"]


@pytest.mark.parametrize("ip", EXTERNAL_IPS)
def test_external_ips_forbidden(client_factory, ip):
    with client_factory(ip, 12345) as c:
        r = c.get("/api/public-schedule")
    assert r.status_code == 403, f"{ip}: {r.text}"
    assert "detail" in r.json()


def test_xff_header_ignored_from_external(external_client):
    """Proxy headers must not grant access (RNF-02: 'se ignoran cabeceras de proxy')."""
    r = external_client.get(
        "/api/public-schedule",
        headers={
            "X-Forwarded-For": "127.0.0.1",
            "X-Real-IP": "127.0.0.1",
            "Forwarded": "for=127.0.0.1",
        },
    )
    assert r.status_code == 403


def test_xff_header_ignored_from_external_with_private_ip(external_client):
    r = external_client.get(
        "/api/public-schedule",
        headers={"X-Forwarded-For": "10.0.0.1, 192.168.1.1"},
    )
    assert r.status_code == 403


# ===========================================================================
# Functional: default date, filters, status, order
# ===========================================================================
def test_default_date_is_today(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p_today = make_patient()
    p_tomorrow = make_patient()
    assert make_appointment(
        patient_id=p_today["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:00",
    ).status_code == 201
    assert make_appointment(
        patient_id=p_tomorrow["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    ).status_code == 201

    r = client.get("/api/public-schedule")  # no date → defaults to today
    assert r.status_code == 200
    payload = r.json()
    assert len(payload) == 1
    assert payload[0]["date"] == TEST_TODAY.isoformat()


def test_filter_by_doctor(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    d1 = make_doctor(first_name="Ana", last_name="Uno")
    d2 = make_doctor(first_name="Luis", last_name="Dos")
    p1 = make_patient()
    p2 = make_patient()
    assert make_appointment(
        patient_id=p1["id"], doctor_id=d1["id"],
        date=TEST_TODAY, start_time="11:00",
    ).status_code == 201
    assert make_appointment(
        patient_id=p2["id"], doctor_id=d2["id"],
        date=TEST_TODAY, start_time="11:30",
    ).status_code == 201

    r = client.get(
        "/api/public-schedule",
        params={"date": TEST_TODAY.isoformat(), "doctor_id": d1["id"]},
    )
    assert r.status_code == 200
    payload = r.json()
    assert len(payload) == 1
    assert payload[0]["doctor_first_name"] == "Ana"
    assert payload[0]["doctor_last_name"] == "Uno"


def test_filter_by_date(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()
    assert make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:00",
    ).status_code == 201
    assert make_appointment(
        patient_id=p2["id"], doctor_id=doctor["id"],
        date=TEST_TOMORROW, start_time="11:00",
    ).status_code == 201

    r_today = client.get(
        "/api/public-schedule", params={"date": TEST_TODAY.isoformat()},
    )
    r_tomorrow = client.get(
        "/api/public-schedule", params={"date": TEST_TOMORROW.isoformat()},
    )

    assert r_today.status_code == 200
    assert r_tomorrow.status_code == 200
    today_payload = r_today.json()
    tomorrow_payload = r_tomorrow.json()
    assert len(today_payload) == 1
    assert len(tomorrow_payload) == 1
    assert today_payload[0]["date"] == TEST_TODAY.isoformat()
    assert tomorrow_payload[0]["date"] == TEST_TOMORROW.isoformat()


def test_only_scheduled_returned(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()
    r_sched = make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:00",
    )
    r_cancelled = make_appointment(
        patient_id=p2["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:30",
    )
    assert r_sched.status_code == 201
    assert r_cancelled.status_code == 201

    r_cancel = client.patch(
        f"/api/appointments/{r_cancelled.json()['id']}",
        json={"status": "CANCELLED"},
        headers=auth_headers,
    )
    assert r_cancel.status_code == 200

    r = client.get(
        "/api/public-schedule", params={"date": TEST_TODAY.isoformat()},
    )
    payload = r.json()
    assert len(payload) == 1
    assert time.fromisoformat(payload[0]["start_time"]) == time(11, 0)


def test_ordered_by_start_time(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    p1 = make_patient()
    p2 = make_patient()
    p3 = make_patient()
    # Insert out of order on purpose.
    assert make_appointment(
        patient_id=p1["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:30",
    ).status_code == 201
    assert make_appointment(
        patient_id=p2["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="10:30",
    ).status_code == 201
    assert make_appointment(
        patient_id=p3["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:00",
    ).status_code == 201

    r = client.get(
        "/api/public-schedule", params={"date": TEST_TODAY.isoformat()},
    )
    payload = r.json()
    starts = [time.fromisoformat(item["start_time"]) for item in payload]
    assert starts == [time(10, 30), time(11, 0), time(11, 30)]


def test_end_time_is_start_plus_thirty(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor()
    patient = make_patient()
    assert make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="15:00",
    ).status_code == 201

    r = client.get(
        "/api/public-schedule", params={"date": TEST_TODAY.isoformat()},
    )
    item = r.json()[0]
    start_t = time.fromisoformat(item["start_time"])
    end_t = time.fromisoformat(item["end_time"])
    expected_end = (
        datetime.combine(date(2000, 1, 1), start_t) + timedelta(minutes=30)
    ).time()
    assert end_t == expected_end


def test_empty_result_returns_empty_list(client):
    r = client.get(
        "/api/public-schedule", params={"date": TEST_TODAY.isoformat()},
    )
    assert r.status_code == 200
    assert r.json() == []


# ===========================================================================
# Data exposure (RF-10: 'No muestra cédula, teléfono, motivo ni observaciones')
# ===========================================================================
PUBLIC_FIELDS = {
    "date", "start_time", "end_time",
    "doctor_first_name", "doctor_last_name",
    "specialty_name",
    "patient_first_name", "patient_last_name",
}

FORBIDDEN_FIELDS = {
    "id", "appointment_id", "patient_id", "doctor_id", "specialty_id",
    "national_id", "phone", "email",
    "reason", "notes", "created_at",
}


def test_no_sensitive_fields_in_payload(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    doctor = make_doctor(first_name="Ana", last_name="Pérez")
    patient = make_patient(
        national_id="0102030405",
        first_name="Juan",
        last_name="López",
        phone="0980000001",
        email="juan.lopez@example.com",
    )
    r_create = make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:00",
        reason="Motivo confidencial",
    )
    assert r_create.status_code == 201
    aid = r_create.json()["id"]
    r_notes = client.patch(
        f"/api/appointments/{aid}",
        json={"notes": "Nota privada del paciente"},
        headers=auth_headers,
    )
    assert r_notes.status_code == 200

    r = client.get(
        "/api/public-schedule", params={"date": TEST_TODAY.isoformat()},
    )
    assert r.status_code == 200
    payload = r.json()
    assert len(payload) == 1
    item = payload[0]

    # Strict allow-list: adding a field here means reviewing data exposure.
    assert set(item.keys()) == PUBLIC_FIELDS
    assert FORBIDDEN_FIELDS.isdisjoint(item.keys())

    # Defense in depth: sensitive strings must not appear anywhere in the body.
    raw = r.text
    for leaked in (
        "0102030405",
        "0980000001",
        "juan.lopez@example.com",
        "Motivo confidencial",
        "Nota privada del paciente",
    ):
        assert leaked not in raw, f"Leaked in response: {leaked}"


def test_names_returned_separately(
    client, auth_headers, make_doctor, make_patient, make_appointment,
):
    """First and last names come as separate fields, not concatenated."""
    doctor = make_doctor(first_name="Ana María", last_name="Pérez Gómez")
    patient = make_patient(first_name="Juan Carlos", last_name="López Ruiz")
    assert make_appointment(
        patient_id=patient["id"], doctor_id=doctor["id"],
        date=TEST_TODAY, start_time="11:00",
    ).status_code == 201

    r = client.get(
        "/api/public-schedule", params={"date": TEST_TODAY.isoformat()},
    )
    item = r.json()[0]
    assert item["doctor_first_name"] == "Ana María"
    assert item["doctor_last_name"] == "Pérez Gómez"
    assert item["patient_first_name"] == "Juan Carlos"
    assert item["patient_last_name"] == "López Ruiz"