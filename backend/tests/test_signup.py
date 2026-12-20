"""Create account with a personal invite code (report SEC15)."""

import threading

import pytest
from conftest import make_client
from markupsafe import escape

from app import security
from app.db import SessionLocal
from app.models.invite import Invite
from app.models.user import User
from app.routes.auth import BAD_INVITE, EMAIL_TAKEN

BAD_INVITE_HTML = str(escape(BAD_INVITE))

PASSWORD = "correct horse"


def make_invite(note=""):
    code = security.new_invite_code()
    with SessionLocal() as db:
        invite = Invite(code_hash=security.hash_invite_code(code), note=note)
        db.add(invite)
        db.commit()
        return invite.id, code


def form(code, email="marco@example.com", password=PASSWORD, confirm=None):
    return {"email": email, "password": password, "confirm_password": confirm or password, "invite_code": code}


def invite_state(number):
    with SessionLocal() as db:
        invite = db.get(Invite, number)
        return invite.state, invite.used_by


def user_count():
    with SessionLocal() as db:
        return db.query(User).count()


# --- Pages ---------------------------------------------------------------------


def test_signup_page_is_public_and_linked(client):
    page = client.get("/signup", follow_redirects=False)
    assert page.status_code == 200
    for name in ("email", "password", "confirm_password", "invite_code"):
        assert f'name="{name}"' in page.text
    assert 'href="/privacy"' in page.text
    assert 'href="/signup"' in client.get("/welcome").text
    assert 'href="/signup"' in client.get("/login").text


# --- Creating an account ---------------------------------------------------------


def test_a_good_code_creates_a_signed_in_account_and_is_spent(client, seclog):
    number, code = make_invite("Marco")
    r = client.post("/signup", data=form(code), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert client.get("/", follow_redirects=False).status_code == 200  # signed in
    with SessionLocal() as db:
        user = db.query(User).filter_by(email="marco@example.com").one()
        assert user.password_hash and user.password_hash != PASSWORD
    assert invite_state(number) == ("used", user.id)
    assert f"account created user={user.id} invite={number}" in seclog.text
    with make_client() as other:  # and the password works elsewhere
        r = other.post("/login", data={"email": "marco@example.com", "password": PASSWORD}, follow_redirects=False)
        assert r.status_code == 303


def test_the_code_can_be_typed_loosely(client):
    _, code = make_invite()
    loose = " " + code.lower().replace("-", " ") + " "
    assert client.post("/signup", data=form(loose), follow_redirects=False).status_code == 303


def test_a_code_works_only_once(client):
    _, code = make_invite()
    assert client.post("/signup", data=form(code), follow_redirects=False).status_code == 303
    with make_client() as other:
        r = other.post("/signup", data=form(code, email="giulia@example.com"))
        assert r.status_code == 400 and BAD_INVITE_HTML in r.text


@pytest.mark.parametrize("state", ["unknown", "cancelled"])
def test_bad_codes_are_refused_with_one_message(client, state):
    number, code = make_invite()
    if state == "unknown":
        code = security.new_invite_code()
    else:
        with SessionLocal() as db:
            from app.timeutil import utcnow

            db.get(Invite, number).cancelled_at = utcnow()
            db.commit()
    r = client.post("/signup", data=form(code))
    assert r.status_code == 400 and BAD_INVITE_HTML in r.text
    assert user_count() == 0


def test_form_comes_back_with_email_and_code_but_never_passwords(client):
    r = client.post("/signup", data=form("WRNG-CODE-HERE"))
    assert r.status_code == 400
    assert 'value="marco@example.com"' in r.text and 'value="WRNG-CODE-HERE"' in r.text
    assert PASSWORD not in r.text


@pytest.mark.parametrize(
    "data, message",
    [
        (form("x", email="not-an-email"), "valid email"),
        (form("x", confirm="something else"), "match"),
        (form("x", password="short"), "at least 8"),
    ],
)
def test_form_problems_come_first_and_cost_no_code_attempt(client, data, message):
    for _ in range(12):  # more than the 10 wrong codes allowed
        r = client.post("/signup", data=data)
        assert r.status_code == 400 and message in r.text
    _, code = make_invite()
    assert client.post("/signup", data=form(code), follow_redirects=False).status_code == 303


def test_taken_email_does_not_spend_the_code(client):
    _, first = make_invite()
    client.post("/signup", data=form(first))
    number, code = make_invite()
    with make_client() as other:
        r = other.post("/signup", data=form(code, email="MARCO@example.com"))
        assert r.status_code == 400 and EMAIL_TAKEN in r.text
    assert invite_state(number) == ("unused", None)


# --- Limits ---------------------------------------------------------------------


def test_ten_wrong_codes_per_hour_per_connection(client):
    for _ in range(10):
        assert client.post("/signup", data=form(security.new_invite_code())).status_code == 400
    _, code = make_invite()
    r = client.post("/signup", data=form(code))
    assert r.status_code == 429  # even a good code waits now
    with make_client(client=("203.0.113.9", 1234)) as elsewhere:
        assert elsewhere.post("/signup", data=form(code), follow_redirects=False).status_code == 303


def test_a_good_code_gives_its_attempt_back(client):
    for i in range(12):
        _, code = make_invite()
        r = client.post("/signup", data=form(code, email=f"p{i}@example.com"), follow_redirects=False)
        if i < 5:
            assert r.status_code == 303
        client.cookies.clear()
    assert not security.invite_failures_by_ip.is_limited("testclient")


def test_five_new_accounts_per_hour_per_connection(client):
    for i in range(5):
        _, code = make_invite()
        assert (
            client.post("/signup", data=form(code, email=f"p{i}@example.com"), follow_redirects=False).status_code
            == 303
        )
        client.cookies.clear()
    number, code = make_invite()
    r = client.post("/signup", data=form(code, email="p5@example.com"))
    assert r.status_code == 429 and "Too many new accounts" in r.text
    assert invite_state(number) == ("unused", None)


def test_user_cap_refuses_without_spending_the_code(client, monkeypatch):
    monkeypatch.setattr(security, "MAX_USERS", 0)
    number, code = make_invite()
    r = client.post("/signup", data=form(code))
    assert r.status_code == 503 and "No new players" in r.text
    assert invite_state(number) == ("unused", None) and user_count() == 0


def test_busy_server_does_not_count_as_a_new_account(client, monkeypatch):
    def busy(password):
        raise security.PasswordCheckBusy

    with monkeypatch.context() as m:
        m.setattr(security, "hash_password", busy)
        for _ in range(7):
            _, code = make_invite()
            assert client.post("/signup", data=form(code)).status_code == 503
    _, code = make_invite()
    assert client.post("/signup", data=form(code), follow_redirects=False).status_code == 303


def test_one_code_used_twice_at_the_same_moment_makes_one_account(client):
    number, code = make_invite()
    clients = [make_client(client=(f"203.0.113.{i}", 1234)) for i in (1, 2)]
    for c in clients:
        c.__enter__()  # app startup happens here, not in the racing threads
    start = threading.Barrier(2, timeout=10)
    codes = []

    def attempt(c, email):
        start.wait()
        codes.append(c.post("/signup", data=form(code, email=email), follow_redirects=False).status_code)

    threads = [
        threading.Thread(target=attempt, args=(c, f"{n}@example.com")) for n, c in zip("ab", clients, strict=True)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    for c in clients:
        c.__exit__(None, None, None)
    assert sorted(codes) == [303, 400]
    assert user_count() == 1 and invite_state(number)[0] == "used"


# --- DQ_SIGNUP ---------------------------------------------------------------------


def test_closed_signup(client, monkeypatch):
    monkeypatch.setattr(security, "SIGNUP_MODE", "closed")
    page = client.get("/signup")
    assert "Sign-up is closed right now" in page.text and 'name="invite_code"' not in page.text
    assert 'href="/signup"' not in client.get("/welcome").text
    assert 'href="/signup"' not in client.get("/login").text
    number, code = make_invite()
    assert client.post("/signup", data=form(code)).status_code == 403
    assert user_count() == 0 and invite_state(number) == ("unused", None)


@pytest.mark.parametrize(
    "setting, mode",
    [("invite", "invite"), (" Invite ", "invite"), ("closed", "closed"), ("open", "closed"), ("", "closed")],
)
def test_unknown_signup_setting_means_closed(setting, mode):
    assert security.signup_mode(setting) == mode


def test_registered_user_is_sent_home(client):
    _, code = make_invite()
    client.post("/signup", data=form(code))
    r = client.get("/signup", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
