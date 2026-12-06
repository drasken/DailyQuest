"""Internet-exposure hardening for the v0.1 alpha: error pages, request size
limit, user cap, password-change limiter and security logging."""

import logging

import pytest
from conftest import make_client, make_guest, play_day, quest_ids, register, start_quest
from fastapi import HTTPException

from app import security
from app.main import app
from app.security_middleware import MAX_BODY_BYTES

HX = {"HX-Request": "true"}


# --- Error pages -------------------------------------------------------------


def test_unknown_page_renders_html_not_json(guest):
    r = guest.get("/no-such-page")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "Not found" in r.text and '"detail"' not in r.text
    assert "content-security-policy" in r.headers


def test_htmx_errors_are_short_text(guest, clock):
    start_quest(guest)
    dq_id, _ = quest_ids(guest)
    play_day(guest, clock)
    r = guest.post(f"/daily-quests/{dq_id}/close", headers=HX)
    assert r.status_code == 409
    assert r.headers["content-type"].startswith("text/plain")
    assert r.text == "Daily Quest is already closed"


def test_validation_error_does_not_echo_input(guest):
    r = guest.post(
        "/quest/new", data={"character_name": "x" * 500, "objective": "o", "major_award": "a", "minor_award": "b"}
    )
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("text/html")
    assert "x" * 500 not in r.text and "character_name" not in r.text


@app.get("/__test_redirect")
def _redirect():
    raise HTTPException(status_code=303, headers={"Location": "/welcome"})


def test_redirect_exceptions_still_redirect(guest):
    # get_current_user raises a 303 HTTPException; the handler must keep it a redirect.
    r = guest.get("/__test_redirect", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/welcome"


@app.get("/__test_boom")
def _boom():
    raise RuntimeError("boom")


def test_unhandled_error_is_html_with_security_headers():
    with make_client(raise_server_exceptions=False) as c:
        c.post("/welcome/guest", follow_redirects=False)
        r = c.get("/__test_boom")
    assert r.status_code == 500
    assert "boom" not in r.text and "Traceback" not in r.text
    assert "Something went wrong" in r.text
    assert "content-security-policy" in r.headers and r.headers["x-frame-options"] == "DENY"


# --- Request size limit ------------------------------------------------------


def test_large_declared_body_refused(guest, clock):
    start_quest(guest)
    dq_id, _ = quest_ids(guest)
    r = guest.patch(
        f"/daily-quests/{dq_id}",
        content=b"mission_text=" + b"a" * MAX_BODY_BYTES,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 413
    assert "content-security-policy" in r.headers


def test_large_streamed_body_refused(guest, clock):
    start_quest(guest)
    dq_id, _ = quest_ids(guest)

    def chunks():  # no Content-Length: sent chunked
        yield b"mission_text="
        for _ in range(10):
            yield b"a" * (MAX_BODY_BYTES // 4)

    r = guest.patch(
        f"/daily-quests/{dq_id}", content=chunks(), headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert r.status_code == 413
    assert "aaaa" not in guest.get("/quest").text


def test_normal_body_still_accepted(guest, clock):
    start_quest(guest, objective="o" * 1000, character_description="d" * 1000)
    dq_id, _ = quest_ids(guest)
    assert guest.patch(f"/daily-quests/{dq_id}", data={"mission_text": "m" * 2000}).status_code == 204


# --- User cap ----------------------------------------------------------------


def test_user_cap_blocks_new_guests(monkeypatch, guest):
    monkeypatch.setattr(security, "MAX_USERS", 1)
    with make_client() as c:
        r = c.post("/welcome/guest", follow_redirects=False)
    assert r.status_code == 503
    assert "No new players" in r.text
    assert guest.get("/", follow_redirects=False).status_code == 200  # existing user unaffected


# --- Password change limiter -------------------------------------------------


def test_password_change_limiter_is_separate_from_login(guest):
    email, password = register(guest)
    for _ in range(5):
        r = guest.post(
            "/settings/change-password",
            data={"current_password": "wrong pass", "new_password": "newpass123", "confirm_password": "newpass123"},
        )
        assert r.status_code == 400
    r = guest.post(
        "/settings/change-password",
        data={"current_password": password, "new_password": "newpass123", "confirm_password": "newpass123"},
    )
    assert r.status_code == 429
    # Login for the same account isn't affected by the change-password counter.
    with make_client() as other:
        assert (
            other.post("/login", data={"email": email, "password": password}, follow_redirects=False).status_code == 303
        )


# --- Security logging --------------------------------------------------------


@pytest.fixture
def seclog(caplog):
    logger = logging.getLogger("dailyquest")
    logger.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger="dailyquest")
    yield caplog
    logger.removeHandler(caplog.handler)


def test_failed_login_logged_without_full_email_or_password(seclog):
    c = make_guest()
    c.post("/login", data={"email": "victim@example.com", "password": "secret-guess"})
    text = seclog.text
    assert "login failed" in text and "v***@example.com" in text
    assert "victim@" not in text and "secret-guess" not in text


def test_guest_creation_and_cross_site_logged(seclog):
    c = make_guest()
    c.post("/logout", headers={"Sec-Fetch-Site": "cross-site"})
    assert "guest created" in seclog.text and "cross-site POST /logout refused" in seclog.text


def test_mask_email():
    assert security.mask_email("rudy@example.com") == "r***@example.com"
    assert security.mask_email("nonsense") == "***"


# --- Client IP behind Cloudflare -------------------------------------------


def test_client_ip_uses_cf_connecting_ip_not_spoofable_forwarded_for():
    from starlette.requests import Request

    def req(headers):
        raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
        return Request({"type": "http", "headers": raw, "client": ("10.0.0.2", 1234)})

    assert security.client_ip(req({"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "1.1.1.1"})) == "203.0.113.7"
    assert security.client_ip(req({"CF-Connecting-IP": "not an ip"})) == "10.0.0.2"
    assert security.client_ip(req({})) == "10.0.0.2"


def test_guest_limit_cannot_be_dodged_by_rotating_forwarded_for(client):
    codes = []
    for i in range(11):
        with make_client() as c:
            headers = {"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": f"198.51.100.{i}"}
            codes.append(c.post("/welcome/guest", headers=headers, follow_redirects=False).status_code)
    assert codes[:10] == [303] * 10 and codes[10] == 429


def test_mask_email_strips_control_characters():
    assert "\n" not in security.mask_email("a@b.com\nINFO: forged line")
