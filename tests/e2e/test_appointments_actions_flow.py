"""E2E: admin appointment panel actions (RF-08 + RF-09 + design §12).

Two flows:

1. Filters → "Limpiar filtros" restores the full listing and clears
   every filter input.
2. Observations modal: save persists the note (reopening shows it),
   and "Cancelar" closes the modal without persisting the edit.

A single E2E DB is shared across the session, so each test isolates its
own data with a `uuid4().hex[:6]` suffix and picks a future business
date. The E2E server uses real wall-clock time (no frozen clock).
"""
from __future__ import annotations

import uuid

from playwright.sync_api import Page, expect


def _login(page: Page, credentials: dict) -> None:
    page.goto("/login.html")
    page.fill("#username", credentials["username"])
    page.fill("#password", credentials["password"])
    page.click("#submit-btn")
    page.wait_for_url("**/admin/appointments.html")


def _open_appointments_panel(page: Page, credentials: dict) -> None:
    _login(page, credentials)
    page.goto("/admin/appointments.html")
    page.wait_for_function(
        """() => {
            const wrap = document.getElementById('table-wrap');
            const empty = document.getElementById('empty-message');
            return (wrap && !wrap.hidden)
                || (empty && !empty.hidden);
        }""",
        timeout=10000,
    )


# ---------------------------------------------------------------------------
# 1. Filters and "Limpiar filtros"
# ---------------------------------------------------------------------------
def test_clear_filters_restores_full_listing(
    page, admin_credentials, make_doctor, make_patient, api, next_business_date,
):
    suffix = uuid.uuid4().hex[:6]
    doc_a = make_doctor(
        first_name=f"CA{suffix}", last_name=f"FiltA{suffix}",
    )
    doc_b = make_doctor(
        first_name=f"CB{suffix}", last_name=f"FiltB{suffix}",
    )
    pat_a1 = make_patient(
        national_id=f"FA{suffix}", first_name=f"Fa{suffix}", last_name=f"FP{suffix}",
    )
    pat_a2 = make_patient(
        national_id=f"FB{suffix}", first_name=f"Fb{suffix}", last_name=f"FP{suffix}",
    )
    pat_a3 = make_patient(
        national_id=f"FC{suffix}", first_name=f"Fc{suffix}", last_name=f"FP{suffix}",
    )
    target_date = next_business_date(offset_days=6)

    def _create(doctor, patient, slot):
        r = api.post(
            "/api/appointments",
            json={
                "patient_id": patient["id"],
                "doctor_id": doctor["id"],
                "date": target_date.isoformat(),
                "start_time": slot,
                "reason": "Filtro E2E",
            },
        )
        assert r.status_code == 201, r.text
        return r.json()

    _create(doc_a, pat_a1, "08:00")
    _create(doc_b, pat_a2, "08:30")
    a3 = _create(doc_a, pat_a3, "09:00")
    r_cancel = api.patch(
        f"/api/appointments/{a3['id']}", json={"status": "CANCELLED"},
    )
    assert r_cancel.status_code == 200

    _open_appointments_panel(page, admin_credentials)

    rows = page.locator("#appointments-tbody tr")
    row_a1 = rows.filter(has_text=f"Fa{suffix}")
    row_a2 = rows.filter(has_text=f"Fb{suffix}")
    row_a3 = rows.filter(has_text=f"Fc{suffix}")

    expect(row_a1).to_have_count(1, timeout=10000)
    expect(row_a2).to_have_count(1)
    expect(row_a3).to_have_count(1)
    initial_count = rows.count()
    assert initial_count >= 3

    page.select_option("#filter-status", "SCHEDULED")
    expect(row_a3).to_have_count(0, timeout=5000)
    expect(row_a1).to_have_count(1)
    expect(row_a2).to_have_count(1)
    filtered_count = rows.count()
    assert filtered_count < initial_count

    page.select_option("#filter-doctor", str(doc_a["id"]))
    expect(row_a2).to_have_count(0, timeout=5000)
    expect(row_a1).to_have_count(1)
    expect(row_a3).to_have_count(0)

    page.click("#clear-filters")

    expect(rows).to_have_count(initial_count, timeout=5000)
    expect(row_a1).to_have_count(1)
    expect(row_a2).to_have_count(1)
    expect(row_a3).to_have_count(1)

    assert page.locator("#filter-specialty").input_value() == ""
    assert page.locator("#filter-doctor").input_value() == ""
    assert page.locator("#filter-date").input_value() == ""
    assert page.locator("#filter-status").input_value() == ""


# ---------------------------------------------------------------------------
# 2. Observations modal
# ---------------------------------------------------------------------------
def test_notes_modal_save_and_cancel(
    page, admin_credentials, make_doctor, make_patient, api, next_business_date,
):
    suffix = uuid.uuid4().hex[:6]
    doctor = make_doctor(
        first_name=f"NO{suffix}", last_name=f"NoteDoc{suffix}",
    )
    patient = make_patient(
        national_id=f"NO{suffix}", first_name=f"No{suffix}", last_name=f"NotePat{suffix}",
    )
    target_date = next_business_date(offset_days=9)

    r = api.post(
        "/api/appointments",
        json={
            "patient_id": patient["id"],
            "doctor_id": doctor["id"],
            "date": target_date.isoformat(),
            "start_time": "08:00",
            "reason": "Notas E2E",
        },
    )
    assert r.status_code == 201, r.text

    _open_appointments_panel(page, admin_credentials)

    rows = page.locator("#appointments-tbody tr")
    row = rows.filter(has_text=f"NotePat{suffix}")
    expect(row).to_have_count(1, timeout=10000)

    notes_btn = row.locator("button[data-action='notes']")
    modal = page.locator("#notes-modal")
    textarea = page.locator("#notes-textarea")

    # --- Open: textarea starts empty ---
    notes_btn.click()
    expect(modal).to_be_visible()
    expect(textarea).to_have_value("")

    # --- Save: `saveNotes` hides the modal, then reloads the table async.
    # Capture the pre-save button so we can wait for the table to be
    # re-rendered (the captured element gets detached when renderTable
    # replaces tbody.innerHTML). Only after that is `state.appointments`
    # guaranteed to hold the saved value, so the next modal opening cannot
    # read stale notes.
    stale_btn = notes_btn.element_handle()
    page.fill("#notes-textarea", "nota inicial")
    page.click("#notes-save")
    expect(modal).to_be_hidden()
    page.wait_for_function("el => !el.isConnected", arg=stale_btn, timeout=5000)

    # --- Reopen: saved value present ---
    notes_btn.click()
    expect(modal).to_be_visible()
    expect(textarea).to_have_value("nota inicial")

    # --- Cancel: closes the modal, `state.appointments` untouched ---
    page.fill("#notes-textarea", "nota que no debe guardarse")
    page.click("#notes-cancel")
    expect(modal).to_be_hidden()

    # --- Reopen: the cancelled edit was not persisted ---
    notes_btn.click()
    expect(modal).to_be_visible()
    expect(textarea).to_have_value("nota inicial")

    page.click("#notes-cancel")
    expect(modal).to_be_hidden()