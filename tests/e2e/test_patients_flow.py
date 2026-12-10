"""E2E: create a patient from the form and find it via the search box.

Real wall-clock time is used; `national_id` values are unique per test
and stay far below the 20-character limit. Two noise patients are seeded
via the API so the search assertion has something to filter out — without
them, "row count is 1" would pass even if search did nothing.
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


def test_create_patient_and_find_via_search(
    page, admin_credentials, make_patient,
):
    suffix = uuid.uuid4().hex[:6]
    noise_a = make_patient(
        national_id=f"NOISEA{suffix}",
        first_name=f"N1{suffix}",
        last_name=f"Ap{suffix}",
    )
    noise_b = make_patient(
        national_id=f"NOISEB{suffix}",
        first_name=f"N2{suffix}",
        last_name=f"Ap{suffix}",
    )
    new_patient = {
        "national_id": f"E2E{suffix}",
        "first_name": f"Juan{suffix}",
        "last_name": f"Pat{suffix}",
        "phone": "0990000001",
    }

    _login(page, admin_credentials)
    page.goto("/admin/patients.html")
    expect(page.locator("h1")).to_have_text("Pacientes")

    # --- Create via the form ---
    page.fill("#national_id", new_patient["national_id"])
    page.fill("#first_name", new_patient["first_name"])
    page.fill("#last_name", new_patient["last_name"])
    page.fill("#phone", new_patient["phone"])
    page.click("#submit-btn")

    success = page.locator("#form-success")
    expect(success).to_be_visible(timeout=5000)
    expect(success).to_contain_text("Paciente creado")

    # --- All three patients are listed before filtering ---
    rows = page.locator("#patients-tbody tr")
    expect(rows.filter(has_text=new_patient["national_id"])).to_have_count(1)
    expect(rows.filter(has_text=noise_a["national_id"])).to_have_count(1)
    expect(rows.filter(has_text=noise_b["national_id"])).to_have_count(1)

    new_row = rows.filter(has_text=new_patient["national_id"])
    expect(new_row).to_contain_text(new_patient["first_name"])
    expect(new_row).to_contain_text(new_patient["last_name"])
    expect(new_row).to_contain_text(new_patient["phone"])
    expect(new_row).to_contain_text("Activo")

    # --- Search filters to just the new patient ---
    page.fill("#search", new_patient["national_id"])

    expect(rows.filter(has_text=new_patient["national_id"])).to_have_count(
        1, timeout=5000,
    )
    expect(rows.filter(has_text=noise_a["national_id"])).to_have_count(
        0, timeout=5000,
    )
    expect(rows.filter(has_text=noise_b["national_id"])).to_have_count(0)

    # --- Search with no match shows the empty message ---
    page.fill("#search", f"doesnotexist{suffix}")
    empty = page.locator("#empty-message")
    expect(empty).to_be_visible(timeout=5000)
    expect(empty).to_contain_text("No se encontraron pacientes")