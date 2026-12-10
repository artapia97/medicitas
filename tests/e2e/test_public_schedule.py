"""E2E: public schedule (RF-10) via the index page.

Real wall-clock time is used; the appointments are created via the API
(auth required) and then verified on the unauthenticated public page.

The initial page load queries today's date by default. `_wait_initial_public_load`
waits until that first query settles before the test changes the date, so
the later load isn't racing the initial one.
"""
from __future__ import annotations

import uuid

from playwright.sync_api import Page, expect


def _wait_initial_public_load(page: Page) -> None:
    """Wait until the public schedule's initial date query has rendered."""
    page.wait_for_function(
        """() => {
            const empty = document.getElementById('empty-msg');
            const table = document.getElementById('table-wrap');
            const err = document.getElementById('error-msg');
            return (empty && !empty.hidden)
                || (table && !table.hidden)
                || (err && !err.hidden);
        }""",
        timeout=5000,
    )


def test_public_schedule_shows_appointment_for_date(
    page, make_doctor, make_patient, api, next_business_date,
):
    suffix = uuid.uuid4().hex[:6]
    doctor = make_doctor(
        first_name=f"Ana{suffix}",
        last_name=f"PubDoc{suffix}",
    )
    patient = make_patient(
        national_id=f"CED{suffix}",
        first_name=f"Juan{suffix}",
        last_name=f"PubPat{suffix}",
    )
    target_date = next_business_date(offset_days=3)
    reason = f"Motivo privado {suffix}"

    r = api.post(
        "/api/appointments",
        json={
            "patient_id": patient["id"],
            "doctor_id": doctor["id"],
            "date": target_date.isoformat(),
            "start_time": "09:00",
            "reason": reason,
        },
    )
    assert r.status_code == 201, r.text

    page.goto("/")
    expect(page.locator("h1")).to_have_text("Agenda médica")
    _wait_initial_public_load(page)

    page.fill("#date-input", target_date.isoformat())
    page.dispatch_event("#date-input", "change")

    row = page.locator("#schedule-tbody tr").filter(has_text=f"PubDoc{suffix}")
    expect(row).to_have_count(1, timeout=5000)
    expect(row).to_contain_text("09:00")
    expect(row).to_contain_text(f"PubDoc{suffix}")
    expect(row).to_contain_text(f"Ana{suffix}")
    expect(row).to_contain_text(f"PubPat{suffix}")

    # Sensitive data must not appear in the public table.
    table = page.locator("#schedule-tbody")
    expect(table).not_to_contain_text(reason)
    expect(table).not_to_contain_text(patient["national_id"])


def test_public_schedule_filter_by_doctor(
    page, make_doctor, make_patient, api, next_business_date,
):
    suffix = uuid.uuid4().hex[:6]
    doc_a = make_doctor(
        first_name=f"AAA{suffix}",
        last_name=f"FilterDocA{suffix}",
    )
    doc_b = make_doctor(
        first_name=f"BBB{suffix}",
        last_name=f"FilterDocB{suffix}",
    )
    pat_a = make_patient(
        national_id=f"FilterA{suffix}",
        first_name=f"P1{suffix}",
        last_name=f"FilterPatA{suffix}",
    )
    pat_b = make_patient(
        national_id=f"FilterB{suffix}",
        first_name=f"P2{suffix}",
        last_name=f"FilterPatB{suffix}",
    )
    target_date = next_business_date(offset_days=3)
    target_iso = target_date.isoformat()

    for doctor, patient, slot, reason in (
        (doc_a, pat_a, "08:00", f"Filtro A {suffix}"),
        (doc_b, pat_b, "08:30", f"Filtro B {suffix}"),
    ):
        r = api.post(
            "/api/appointments",
            json={
                "patient_id": patient["id"],
                "doctor_id": doctor["id"],
                "date": target_iso,
                "start_time": slot,
                "reason": reason,
            },
        )
        assert r.status_code == 201, r.text

    page.goto("/")
    _wait_initial_public_load(page)

    page.fill("#date-input", target_iso)
    page.dispatch_event("#date-input", "change")

    rows_a = page.locator("#schedule-tbody tr").filter(has_text=f"FilterDocA{suffix}")
    rows_b = page.locator("#schedule-tbody tr").filter(has_text=f"FilterDocB{suffix}")
    expect(rows_a).to_have_count(1, timeout=5000)
    expect(rows_b).to_have_count(1)

    # The doctor filter now has options for both doctors.
    expect(page.locator("#doctor-filter-group")).to_be_visible()

    # Filter by doctor A → only A's row remains.
    page.select_option(
        "#doctor-select", value=f"AAA{suffix}|FilterDocA{suffix}"
    )
    expect(rows_a).to_have_count(1)
    expect(rows_b).to_have_count(0, timeout=5000)

    # Filter by doctor B → only B's row remains.
    page.select_option(
        "#doctor-select", value=f"BBB{suffix}|FilterDocB{suffix}"
    )
    expect(rows_b).to_have_count(1)
    expect(rows_a).to_have_count(0, timeout=5000)

    # Clear the filter → both rows back.
    page.select_option("#doctor-select", value="")
    expect(rows_a).to_have_count(1)
    expect(rows_b).to_have_count(1)