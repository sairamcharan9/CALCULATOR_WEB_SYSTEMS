"""
Browser tests for layout, form messages, keypad and keyboard use.
Needs a running server, like test_e2e.py.
"""

import uuid

import httpx
import pytest
from playwright.sync_api import expect

from tests.fastapi.e2e.test_e2e import (  # noqa: F401  (fixtures are used by name)
    BASE_URL, _login_and_get_token, _setup_user, browser, page, playwright_instance,
)

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}


def _sign_in(page):
    """Sign in as a new user and return the headers for direct API calls."""
    username, password = _setup_user(uuid.uuid4().hex[:8])
    token = _login_and_get_token(page, username, password)
    return {"Authorization": f"Bearer {token}"}


def _add(headers, path, **body):
    resp = httpx.post(f"{BASE_URL}{path}", json=body, headers=headers, timeout=10)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _saved(headers):
    return httpx.get(f"{BASE_URL}/calculations/", headers=headers, timeout=10).json()


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_every_screen_fits_without_errors(page, size):
    problems = []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.set_viewport_size(size)

    def check(screen):
        outside = page.evaluate("""() => [...document.querySelectorAll('button, input, select, a')]
            .filter(e => e.offsetWidth && (e.getBoundingClientRect().right > innerWidth + 1 || e.getBoundingClientRect().left < 0))
            .map(e => e.id || e.textContent.trim())""")
        assert outside == [], f"{screen}: controls off screen"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{screen}: scrolls sideways"

    for path in ("/register", "/login"):
        page.goto(BASE_URL + path)
        check(path)

    headers = _sign_in(page)
    _add(headers, "/calculations/", a=123456789.125, b=7, type="POWER")
    _add(headers, "/macros/", name="hypotenuse", expression="root(add(power(a, 2), power(b, 2)), 2)")
    page.reload()
    page.wait_for_selector("#calculator-macros-container [data-id]")
    for tab in ("calculator", "macros", "dashboard"):
        page.click(f"#tab-btn-{tab}")
        check(tab)
    page.locator("[id^=edit-btn-]").first.click()
    check("edit")
    page.keyboard.press("Escape")
    page.click("#nav-profile-btn")
    check("profile")
    assert problems == []


def test_keypad_types_decimals_and_starts_fresh(page):
    _sign_in(page)
    page.set_viewport_size(PHONE)
    pad = page.locator(".keypad")
    for key in ("5", ".", "2"):
        pad.get_by_text(key, exact=True).click()
    expect(page.locator("#a")).to_have_value("5.2")
    page.click("#op-add")               # B is still empty: moves on to it
    pad.get_by_text("1", exact=True).click()
    page.click("#op-add")
    expect(page.locator("#result-text")).to_have_text("6.2")
    pad.get_by_text("9", exact=True).click()
    expect(page.locator("#a")).to_have_value("9")
    expect(page.locator("#b")).to_have_value("")


def test_keyboard_only_calculation(page):
    _sign_in(page)
    page.focus("#a")
    page.keyboard.type("-12*4")
    page.keyboard.press("Enter")
    expect(page.locator("#result-text")).to_have_text("-48")
    expect(page.locator("#save-status")).to_have_text("Saved to history")


def test_missing_or_wrong_number_is_not_saved(page):
    headers = _sign_in(page)
    page.click("#op-add")
    expect(page.locator("#a-error")).to_have_text("Enter number A.")
    page.fill("#a", "5")
    page.click("#op-add")
    expect(page.locator("#save-status")).to_contain_text("Now enter number B")
    page.fill("#b", "4x")
    page.click("#op-add")
    expect(page.locator("#b-error")).to_contain_text("Use digits only")
    assert _saved(headers) == []


def test_failed_save_can_be_repeated(page):
    headers = _sign_in(page)
    page.route("**/calculations/", lambda r: r.abort() if r.request.method == "POST" else r.continue_())
    page.fill("#a", "2")
    page.fill("#b", "3")
    page.click("#op-add")
    expect(page.locator("#save-status")).to_contain_text("Not saved to history")
    page.unroute("**/calculations/")
    page.click("#save-btn")
    expect(page.locator("#save-status")).to_have_text("Saved to history")
    expect(page.locator("#save-btn")).to_be_hidden()
    assert [c["result"] for c in _saved(headers)] == [5]


def test_formula_create_run_and_delete(page):
    _sign_in(page)
    page.on("dialog", lambda d: d.accept())
    page.click("#tab-btn-macros")
    page.click("#macro-save-btn")
    expect(page.locator("#macro-name-error")).to_be_visible()
    page.fill("#macro-name-input", "<b>double</b>")
    page.fill("#macro-expr-input", "multiply(a, 2)")
    page.click("#macro-test-btn")
    expect(page.locator("#macro-test-res")).to_have_text("Result: 6")
    page.click("#macro-save-btn")
    expect(page.locator("#macros-tbody .cell-name")).to_have_text("<b>double</b>")  # shown as text

    page.click("#tab-btn-calculator")
    page.fill("#a", "21")               # the formula does not use b, so b may stay empty
    page.click("#calculator-macros-container [data-id]")
    expect(page.locator("#result-text")).to_have_text("42")
    page.click("#tab-btn-dashboard")
    expect(page.locator("#calc-tbody [data-action=read]")).to_have_count(1)
    expect(page.locator("#calc-tbody [data-action=edit]")).to_have_count(0)  # the API cannot edit these

    page.click("#tab-btn-macros")
    page.click("#macros-tbody [data-action=delete]")
    expect(page.locator("#macros-tbody")).to_contain_text("No formulas yet")


def test_edit_dialog_errors_and_escape(page):
    headers = _sign_in(page)
    calc_id = _add(headers, "/calculations/", a=8, b=2, type="DIVIDE")
    page.reload()
    page.click("#tab-btn-dashboard")
    page.click(f"#edit-btn-{calc_id}")
    page.fill("#edit-b", "0")
    page.keyboard.press("Enter")
    expect(page.locator("#edit-b-error")).to_have_text("Cannot divide by zero.")
    page.keyboard.press("Escape")
    expect(page.locator("#edit-modal")).to_be_hidden()
    expect(page.locator(f"#edit-btn-{calc_id}")).to_be_focused()


def test_expired_session_explains_itself(page):
    page.goto(BASE_URL + "/login")
    page.evaluate("localStorage.setItem('auth_token', 'x.eyJzdWIiOiIxIn0.x')")
    page.goto(BASE_URL)
    page.wait_for_url("**/login?expired=1")
    expect(page.locator("#alert-error")).to_contain_text("session has ended")


def test_new_account_lands_on_filled_sign_in(page):
    name = f"new_{uuid.uuid4().hex[:8]}"
    page.goto(BASE_URL + "/register")
    page.fill("#reg-email", f"{name}@example.com")
    page.fill("#reg-username", name)
    page.fill("#reg-password", "SecurePass123!")
    page.fill("#reg-confirm", "SecurePass123?")
    page.click("#register-btn")
    expect(page.locator("#confirm-error")).to_have_text("The passwords do not match.")
    page.fill("#reg-confirm", "SecurePass123!")
    page.click("#register-btn")
    page.wait_for_url("**/login?registered=*")
    expect(page.locator("#login-username")).to_have_value(name)
