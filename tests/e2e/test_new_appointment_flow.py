"""E2E: create an appointment from the admin UI, verify it in the panel,
then cancel it and confirm the status update (RF-06 + RF-07 + RF-09 end to end).

Real wall-clock time is used, so the target date is computed as a future
business day (Mon-Sat, not Sunday) at least two days out.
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


def test_create_appointment_and_cancel(
    page, admin_credentials,
    make_doctor, make_patient,
    next_business_date,
):
    suffix = uuid.uuid4().hex[:6]
    doctor = make_doctor(
        first_name=f"Dr{suffix}",
        last_name=f"Medico{suffix}",
    )
    patient = make_patient(
        national_id=f"E2E{suffix}",
        first_name=f"Juan{suffix}",
        last_name=f"Pat{suffix}",
    )
    target_date = next_business_date(offset_days=2)
    target_iso = target_date.isoformat()
    reason = f"Motivo E2E {suffix}"

    _login(page, admin_credentials)

    # --- New appointment form ---
    page.goto("/admin/new-appointment.html")
    expect(page.locator("h1")).to_have_text("Nueva cita")

    # Patient: search and select from the picker.
    page.fill("#patient-search", patient["national_id"])
    patient_result = page.locator(
        f"#patient-results .patient-result[data-patient-id='{patient['id']}']"
    )
    expect(patient_result).to_be_visible(timeout=5000)
    patient_result.click()
    expect(page.locator("#patient-chip")).to_be_visible()
    expect(page.locator("#patient-chip-label")).to_contain_text(f"Pat{suffix}")

    # Doctor: select by id.
    page.select_option("#doctor-select", value=str(doctor["id"]))

    # Date: set and trigger the change handler.
    page.fill("#date-input", target_iso)
    page.dispatch_event("#date-input", "change")

    # Slot: click the 09:00 button in the morning grid.
    slot = page.locator("#slot-grid-morning .slot[data-time='09:00:00']")
    expect(slot).to_be_visible(timeout=5000)
    slot.click()
    expect(
        page.locator("#slot-grid-morning .slot.selected[data-time='09:00:00']")
    ).to_be_visible()

    # Reason and submit.
    page.fill("#reason", reason)
    page.click("#submit-btn")

    success = page.locator("#form-success")
    expect(success).to_be_visible(timeout=5000)
    expect(success).to_contain_text("Cita registrada")

    # --- Verify in the appointments panel ---
    page.goto("/admin/appointments.html")
    row = page.locator("#appointments-tbody tr").filter(has_text=f"Pat{suffix}")
    expect(row).to_have_count(1, timeout=10000)
    expect(row).to_contain_text(
        f"{target_date.day:02d}/{target_date.month:02d}/{target_date.year}"
    )
    expect(row).to_contain_text("09:00")
    expect(row).to_contain_text(f"Medico{suffix}")
    expect(row).to_contain_text(f"Dr{suffix}")
    expect(row).to_contain_text(reason)
    expect(row.locator(".badge")).to_have_text("Agendada")

    # --- Cancel and verify the status changes ---
    page.once("dialog", lambda dialog: dialog.accept())
    row.locator("button[data-action='cancel']").click()
    expect(row.locator(".badge")).to_have_text("Cancelada", timeout=5000)