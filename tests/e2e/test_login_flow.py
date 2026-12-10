"""E2E: administrator login flow (RF-01 + RNF-02).

Covers:
- successful login redirects to the appointments panel and stores the JWT;
- wrong password shows an error, stays on /login.html, no token stored;
- visiting an admin page without a session redirects to /login.html;
- logout clears the token and redirects to /login.html, and the admin
  pages become inaccessible again until login.

Traces and screenshots on failure are captured by the `--tracing` and
`--screenshot` CLI flags documented in the run command (see the note at
the end of the file).
"""
from __future__ import annotations

import re

from playwright.sync_api import Page, expect


LOGIN_URL_GLOB = "**/login.html"
ADMIN_URL_GLOB = "**/admin/appointments.html"


def _fill_and_submit(page: Page, username: str, password: str) -> None:
    page.fill("#username", username)
    page.fill("#password", password)
    page.click("#submit-btn")


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------
def test_successful_login_redirects_and_sets_token(page, admin_credentials):
    page.goto("/login.html")
    expect(page.locator("#submit-btn")).to_have_text("Ingresar")

    _fill_and_submit(
        page, admin_credentials["username"], admin_credentials["password"],
    )

    page.wait_for_url(ADMIN_URL_GLOB)
    # The admin page mounted its nav and header (JS module ran to completion).
    expect(page.locator("h1")).to_have_text("Citas")
    expect(page.locator("#nav-logout")).to_be_visible()

    token = page.evaluate("() => sessionStorage.getItem('medicitas_token')")
    assert token, "expected the JWT to be stored in sessionStorage"
    assert token.count(".") == 2, "expected a three-segment JWT"


# ---------------------------------------------------------------------------
# Wrong password
# ---------------------------------------------------------------------------
def test_wrong_password_shows_error_and_stays_on_login(page, admin_credentials):
    page.goto("/login.html")
    _fill_and_submit(
        page, admin_credentials["username"], "definitely-wrong-password",
    )

    error = page.locator("#form-error")
    expect(error).to_be_visible()
    expect(error).not_to_be_empty()

    # No redirect happened: still on the login page.
    assert re.search(r"/login\.html$", page.url), page.url
    token = page.evaluate("() => sessionStorage.getItem('medicitas_token')")
    assert token is None


# ---------------------------------------------------------------------------
# Admin page without session
# ---------------------------------------------------------------------------
def test_admin_page_without_session_redirects_to_login(page):
    page.goto("/admin/appointments.html")
    page.wait_for_url(LOGIN_URL_GLOB)
    assert re.search(r"/login\.html$", page.url), page.url


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------
def test_logout_clears_token_and_redirects_to_login(page, admin_credentials):
    # Log in first.
    page.goto("/login.html")
    _fill_and_submit(
        page, admin_credentials["username"], admin_credentials["password"],
    )
    page.wait_for_url(ADMIN_URL_GLOB)
    assert page.evaluate(
        "() => sessionStorage.getItem('medicitas_token')"
    ) is not None

    # Log out.
    page.click("#nav-logout")
    page.wait_for_url(LOGIN_URL_GLOB)
    assert page.evaluate(
        "() => sessionStorage.getItem('medicitas_token')"
    ) is None

    # The session is truly gone: visiting an admin page redirects again.
    page.goto("/admin/appointments.html")
    page.wait_for_url(LOGIN_URL_GLOB)
    assert re.search(r"/login\.html$", page.url), page.url