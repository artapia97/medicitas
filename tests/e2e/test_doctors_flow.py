"""E2E: the "Activo" checkbox in the doctors form (RF-03).

Design rule: `is_active` must be sent explicitly on PUT, so the form
exposes it only in edit mode. On create the checkbox is hidden; opening
an existing doctor for edit shows it, and the checkbox reflects the
persisted state (checked when active, unchecked when inactive).
"""
from __future__ import annotations

from playwright.sync_api import Page, expect


def _login(page: Page, credentials: dict) -> None:
    page.goto("/login.html")
    page.fill("#username", credentials["username"])
    page.fill("#password", credentials["password"])
    page.click("#submit-btn")
    page.wait_for_url("**/admin/appointments.html")


def _edit_row_for_doctor(page: Page, doctor: dict):
    row = page.locator("#doctors-tbody tr").filter(
        has_text=doctor["license_number"]
    )
    expect(row).to_have_count(1, timeout=5000)
    row.locator("button[data-edit-id]").click()
    return row


def test_create_doctor_form_hides_is_active_checkbox(
    page, admin_credentials, make_doctor,
):
    doctor = make_doctor()  # active by default

    _login(page, admin_credentials)
    page.goto("/admin/doctors.html")
    expect(page.locator("h1")).to_have_text("Médicos")

    # --- Create mode: the "Activo" checkbox is not shown ---
    expect(page.locator("#form-title")).to_have_text("Nuevo médico")
    expect(page.locator("#submit-btn")).to_have_text("Crear")
    expect(page.locator("#cancel-btn")).to_be_hidden()
    expect(page.locator("#is-active-group")).to_be_hidden()

    # --- Enter edit mode: the checkbox becomes visible and reflects state ---
    _edit_row_for_doctor(page, doctor)
    expect(page.locator("#is-active-group")).to_be_visible()
    expect(page.locator("#is_active")).to_be_checked()
    expect(page.locator("#form-title")).to_have_text(
        f"Editar médico #{doctor['id']}"
    )
    expect(page.locator("#submit-btn")).to_have_text("Guardar")
    expect(page.locator("#cancel-btn")).to_be_visible()

    # --- Cancel returns to create mode, hiding the checkbox again ---
    page.click("#cancel-btn")
    expect(page.locator("#is-active-group")).to_be_hidden()
    expect(page.locator("#is_active")).not_to_be_checked()
    expect(page.locator("#form-title")).to_have_text("Nuevo médico")
    expect(page.locator("#submit-btn")).to_have_text("Crear")
    expect(page.locator("#cancel-btn")).to_be_hidden()


def test_edit_inactive_doctor_shows_unchecked_checkbox(
    page, admin_credentials, api, make_doctor,
):
    """The checkbox reflects the persisted is_active, not a hard-coded default."""
    doctor = make_doctor()
    r = api.put(
        f"/api/doctors/{doctor['id']}",
        json={
            "first_name": doctor["first_name"],
            "last_name": doctor["last_name"],
            "license_number": doctor["license_number"],
            "phone": doctor["phone"],
            "email": doctor["email"],
            "specialty_id": doctor["specialty_id"],
            "is_active": False,
        },
    )
    assert r.status_code == 200, r.text

    _login(page, admin_credentials)
    page.goto("/admin/doctors.html")

    row = _edit_row_for_doctor(page, doctor)
    # Sanity check that the row really represents the inactive doctor.
    expect(row).to_contain_text("Inactivo")

    expect(page.locator("#is-active-group")).to_be_visible()
    expect(page.locator("#is_active")).not_to_be_checked()