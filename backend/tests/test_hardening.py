"""Internet-exposure hardening for the v0.1 alpha: error pages, request size
limit, user cap, password-change limiter and security logging."""

import logging

from conftest import PASSWORD, make_client, make_player, play_day, quest_ids, sign_up, start_quest
from fastapi import HTTPException

from app import security
from app.main import app
from app.security_middleware import MAX_BODY_BYTES

HX = {"HX-Request": "true"}


# --- Error pages -------------------------------------------------------------


def test_unknown_page_renders_html_not_json(player):
    r = player.get("/no-such-page")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "Not found" in r.text and '"detail"' not in r.text
    assert "content-security-policy" in r.headers


def test_htmx_errors_are_short_text(player, clock):
    start_quest(player)
    dq_id, _ = quest_ids(player)
    play_day(player, clock)
    r = player.post(f"/daily-quests/{dq_id}/close", headers=HX)
    assert r.status_code == 409
    assert r.headers["content-type"].startswith("text/plain")
    assert r.text == "Daily Quest is already closed"


def test_validation_error_does_not_echo_input(player):
    r = player.post(
        "/quest/new", data={"character_name": "x" * 500, "objective": "o", "major_award": "a", "minor_award": "b"}
    )
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("text/html")
    assert "x" * 500 not in r.text and "character_name" not in r.text


@app.get("/__test_redirect")
def _redirect():
    raise HTTPException(status_code=303, headers={"Location": "/welcome"})


def test_redirect_exceptions_still_redirect(player):
    # get_current_user raises a 303 HTTPException; the handler must keep it a redirect.
    r = player.get("/__test_redirect", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/welcome"


@app.get("/__test_boom")
def _boom():
    raise RuntimeError("boom")


def test_unhandled_error_is_html_with_security_headers():
    with make_client(raise_server_exceptions=False) as c:
        sign_up(c)
        r = c.get("/__test_boom")
    assert r.status_code == 500
    assert "boom" not in r.text and "Traceback" not in r.text
    assert "Something went wrong" in r.text
    assert "content-security-policy" in r.headers and r.headers["x-frame-options"] == "DENY"


# --- Request size limit ------------------------------------------------------


def test_large_declared_body_refused(player, clock):
    start_quest(player)
    dq_id, _ = quest_ids(player)
    r = player.patch(
        f"/daily-quests/{dq_id}",
        content=b"mission_text=" + b"a" * MAX_BODY_BYTES,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 413
    assert "content-security-policy" in r.headers


def test_large_streamed_body_refused(player, clock):
    start_quest(player)
    dq_id, _ = quest_ids(player)

    def chunks():  # no Content-Length: sent chunked
        yield b"mission_text="
        for _ in range(10):
            yield b"a" * (MAX_BODY_BYTES // 4)

    r = player.patch(
        f"/daily-quests/{dq_id}", content=chunks(), headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert r.status_code == 413
    assert "aaaa" not in player.get("/quest").text


def test_normal_body_still_accepted(player, clock):
    start_quest(player, objective="o" * 1000, character_description="d" * 1000)
    dq_id, _ = quest_ids(player)
    assert player.patch(f"/daily-quests/{dq_id}", data={"mission_text": "m" * 2000}).status_code == 204


# --- User cap ----------------------------------------------------------------


def test_user_cap_blocks_new_accounts(monkeypatch, player):
    monkeypatch.setattr(security, "MAX_USERS", 1)
    with make_client() as c:
        code = security.new_invite_code()
        from app.db import SessionLocal
        from app.models.invite import Invite

        with SessionLocal() as db:
            db.add(Invite(code_hash=security.hash_invite_code(code)))
            db.commit()
        form = {"email": "late@example.com", "password": PASSWORD, "confirm_password": PASSWORD}
        r = c.post("/signup", data={**form, "invite_code": code}, follow_redirects=False)
    assert r.status_code == 503
    assert "No new players" in r.text
    assert player.get("/", follow_redirects=False).status_code == 200  # existing user unaffected


# --- Password change limiter -------------------------------------------------


def test_password_change_limiter_is_separate_from_login(player):
    email, password = "hero@example.com", PASSWORD
    for _ in range(5):
        r = player.post(
            "/settings/change-password",
            data={"current_password": "wrong pass", "new_password": "newpass123", "confirm_password": "newpass123"},
        )
        assert r.status_code == 400
    r = player.post(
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


def test_failed_login_logged_without_full_email_or_password(seclog):
    c = make_player()
    c.post("/login", data={"email": "victim@example.com", "password": "secret-guess"})
    text = seclog.text
    assert "login failed" in text and "v***@example.com" in text
    assert "victim@" not in text and "secret-guess" not in text


def test_account_creation_and_cross_site_logged(seclog):
    c = make_player()
    c.post("/logout", headers={"Sec-Fetch-Site": "cross-site"})
    assert "account created" in seclog.text and "cross-site POST /logout refused" in seclog.text


def test_forged_log_lines_are_escaped(seclog):
    """A %0a in the path is decoded to a real line break before it's logged;
    printed as is, it would start a fake log line (report SEC6)."""
    c = make_client()
    c.post("/x%0aINFO: [dailyquest.auth] login ok user=FORGED", headers={"Sec-Fetch-Site": "cross-site"})
    (record,) = [r for r in seclog.records if "cross-site" in r.getMessage()]
    printed = logging.getLogger("dailyquest").handlers[0].format(record)
    assert "\n" not in printed and "/x\\x0aINFO" in printed


def test_log_escaping_keeps_tracebacks_and_accents():
    from app.logging_config import SingleLineFormatter

    fmt = SingleLineFormatter("%(message)s")
    assert fmt.format(logging.makeLogRecord({"msg": "caf\u00e9 \x1b[31m tab\there\u2028x"})) == (
        "caf\u00e9 \\x1b[31m tab\\x09here\\u2028x"
    )
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = logging.makeLogRecord({"msg": "failed", "exc_info": sys.exc_info()})
    assert fmt.format(record).startswith("failed\nTraceback")


def test_mask_email():
    assert security.mask_email("rudy@example.com") == "r***@example.com"
    assert security.mask_email("nonsense") == "***"


# --- Client IP and per-IP limit keys ---------------------------------------


def _request(host, headers=None):
    from starlette.requests import Request

    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "headers": raw, "client": (host, 1234) if host else None})


def test_client_ip_ignores_cf_connecting_ip():
    # Without Cloudflare anyone can send this header (SEC14): only the address
    # uvicorn put in request.client (from Caddy's X-Forwarded-For) counts.
    assert security.client_ip(_request("10.0.0.2", {"CF-Connecting-IP": "203.0.113.7"})) == "10.0.0.2"
    assert security.client_ip(_request("::ffff:198.51.100.4")) == "198.51.100.4"
    assert security.client_ip(_request("testclient")) == "testclient"
    assert security.client_ip(_request(None)) == "unknown"


def test_rate_limit_key_groups_ipv6_by_64():
    assert security.rate_limit_key("203.0.113.7") == "203.0.113.7"
    assert security.rate_limit_key("2001:db8:1:2:aaaa::1") == "2001:db8:1:2::/64"
    assert security.rate_limit_key("2001:db8:1:2:ffff:1:2:3") == "2001:db8:1:2::/64"
    assert security.rate_limit_key("2001:db8:1:3::1") == "2001:db8:1:3::/64"
    assert security.rate_limit_key("testclient") == "testclient"


def _wrong_code(client, headers=None):
    form = {
        "email": "x@example.com",
        "password": PASSWORD,
        "confirm_password": PASSWORD,
        "invite_code": "AAAA-BBBB-CCCC",
    }
    return client.post("/signup", data=form, headers=headers or {}).status_code


def test_ip_limit_cannot_be_dodged_by_forging_cf_connecting_ip(client):
    codes = []
    for i in range(11):
        with make_client() as c:
            codes.append(_wrong_code(c, {"CF-Connecting-IP": f"198.51.100.{i}"}))
    assert codes[:10] == [400] * 10 and codes[10] == 429


def test_ip_limit_counts_an_ipv6_64_as_one_visitor(client):
    codes = []
    for i in range(11):
        with make_client(client=(f"2001:db8:1:2::{i + 1:x}", 1234)) as c:
            codes.append(_wrong_code(c))
    assert codes[:10] == [400] * 10 and codes[10] == 429
    with make_client(client=("2001:db8:1:3::1", 1234)) as c:  # another connection
        assert _wrong_code(c) == 400


def test_logs_keep_the_full_ipv6_address(client, seclog):
    with make_client(client=("2001:db8:1:2::abcd", 1234)) as c:
        _wrong_code(c)
    assert "ip=2001:db8:1:2::abcd" in seclog.text


def test_mask_email_strips_control_characters():
    assert "\n" not in security.mask_email("a@b.com\nINFO: forged line")


# --- Password checks under load (SEC8) --------------------------------------


def test_password_checks_run_two_at_a_time_and_refuse_beyond_the_queue(monkeypatch):
    import threading
    import time

    import bcrypt

    running = 0
    most = 0
    lock = threading.Lock()

    def slow_checkpw(password, hashed):
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return False

    monkeypatch.setattr(bcrypt, "checkpw", slow_checkpw)
    allowed = security.PASSWORD_CHECKS_RUNNING + security.PASSWORD_CHECKS_WAITING
    start = threading.Barrier(allowed + 5)
    outcomes = []

    def attempt():
        start.wait()
        try:
            security.verify_password("x" * 10, None)
            outcomes.append("checked")
        except security.PasswordCheckBusy:
            outcomes.append("busy")

    threads = [threading.Thread(target=attempt) for _ in range(allowed + 5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert most == security.PASSWORD_CHECKS_RUNNING
    assert outcomes.count("checked") == allowed and outcomes.count("busy") == 5
    security.verify_password("x" * 10, None)  # every slot was given back


def _always_busy(*args, **kwargs):
    raise security.PasswordCheckBusy


def test_busy_login_is_503_and_not_a_failed_attempt(player, monkeypatch, seclog):
    client = player
    client.post("/logout")
    with monkeypatch.context() as m:
        m.setattr(security, "verify_password", _always_busy)
        for _ in range(8):  # more than the 5 failures an email may have
            r = client.post("/login", data={"email": "hero@example.com", "password": "correct horse"})
            assert r.status_code == 503 and "busy" in r.text
            assert r.headers["retry-after"] == "5"
    assert "too many in progress" in seclog.text
    r = client.post("/login", data={"email": "hero@example.com", "password": "correct horse"}, follow_redirects=False)
    assert r.status_code == 303


def test_busy_password_change_is_not_a_failed_attempt(player, monkeypatch):
    client = player
    form = {"current_password": "correct horse", "new_password": "new horse 123", "confirm_password": "new horse 123"}
    with monkeypatch.context() as m:
        m.setattr(security, "verify_password", _always_busy)
        for _ in range(8):
            assert client.post("/settings/change-password", data=form).status_code == 503
    assert client.post("/settings/change-password", data=form).status_code == 200
