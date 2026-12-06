"""Sessions, login/logout, credentials. Audit findings A1-A13."""

from datetime import timedelta

from conftest import make_client, make_guest, register, start_quest

from app.db import SessionLocal
from app.models.session import Session
from app.models.user import User
from app.security import hash_session_token
from app.session_middleware import ANONYMOUS_SESSION_TTL, REFRESH_INTERVAL, purge_stale_sessions_and_guests
from app.timeutil import utcnow


def _session_cookies(response, name="dq_session"):
    return [h for h in response.headers.get_list("set-cookie") if h.startswith(name + "=")]


def test_anonymous_visitor_is_sent_to_welcome(client):
    r = client.get("/quest", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/welcome"


def test_htmx_request_without_session_gets_full_page_redirect(client):
    r = client.patch("/tasks/x", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.headers.get("hx-redirect") == "/welcome"


def test_guest_cookie_flags_over_http(client):
    r = client.post("/welcome/guest", follow_redirects=False)
    (cookie,) = _session_cookies(r)
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie


def test_cookie_is_secure_over_https():
    """S7: over HTTPS the cookie uses the __Host- prefix (Secure, Path=/, no
    Domain), so a sibling subdomain can't plant or overwrite it."""
    with make_client(base_url="https://testserver") as c:
        r = c.post("/welcome/guest", follow_redirects=False)
        assert _session_cookies(r) == []
        (cookie,) = _session_cookies(r, "__Host-dq_session")
        assert "Secure" in cookie and "Path=/" in cookie and "Domain" not in cookie
        assert "strict-transport-security" in r.headers
        # The prefixed cookie is the one that's read back.
        assert c.get("/", follow_redirects=False).status_code == 200
        # A plain dq_session cookie (e.g. tossed by a subdomain) is ignored.
        token = c.cookies.get("__Host-dq_session")
        c.cookies.clear()
        c.cookies.set("dq_session", token)
        assert c.get("/", follow_redirects=False).status_code == 303


def test_only_token_hash_is_stored(guest):
    token = guest.cookies.get("dq_session")
    with SessionLocal() as db:
        assert db.get(Session, token) is None
        assert db.get(Session, hash_session_token(token)) is not None


def test_login_from_guest_session_switches_account():
    """A1: the old guest cookie used to be re-set after login, silently undoing it."""
    owner = make_guest()
    email, password = register(owner)

    other = make_guest()
    old_token = other.cookies.get("dq_session")
    r = other.post("/login", data={"email": email, "password": password}, follow_redirects=False)
    assert r.status_code == 303
    assert len(_session_cookies(r)) == 1
    assert other.cookies.get("dq_session") != old_token
    assert "Logged in as hero@example.com" in other.get("/").text
    with SessionLocal() as db:  # the abandoned guest session is gone
        assert db.get(Session, hash_session_token(old_token)) is None


def test_login_page_warns_guest_with_progress(guest, clock):
    assert "leaves this Guest" not in guest.get("/login").text
    start_quest(guest)
    assert "leaves this Guest" in guest.get("/login").text


def test_logout_revokes_session(guest):
    token = guest.cookies.get("dq_session")
    r = guest.post("/logout", follow_redirects=False)
    assert r.headers["location"] == "/welcome"
    (cookie,) = _session_cookies(r)
    assert "Max-Age=0" in cookie or 'dq_session=""' in cookie
    c = make_client()
    c.cookies.set("dq_session", token)
    assert c.get("/", follow_redirects=False).status_code == 303


def test_session_expiry_slides_in_db(guest):
    """A5: expires_at is renewed (throttled) and the cookie re-sent."""
    token_hash = hash_session_token(guest.cookies.get("dq_session"))
    with SessionLocal() as db:
        s = db.get(Session, token_hash)
        s.expires_at = utcnow() + timedelta(days=10)
        db.commit()
    r = guest.get("/")
    assert len(_session_cookies(r)) == 1
    with SessionLocal() as db:
        assert db.get(Session, token_hash).expires_at > utcnow() + ANONYMOUS_SESSION_TTL - REFRESH_INTERVAL
    assert _session_cookies(guest.get("/")) == []  # no write/cookie on every request


def test_expired_session_redirects(guest):
    with SessionLocal() as db:
        s = db.get(Session, hash_session_token(guest.cookies.get("dq_session")))
        s.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert guest.get("/", follow_redirects=False).status_code == 303


def test_registering_gives_registered_lifetime_session(guest):
    old = guest.cookies.get("dq_session")
    register(guest)
    new = guest.cookies.get("dq_session")
    assert new != old  # rotated
    with SessionLocal() as db:
        s = db.get(Session, hash_session_token(new))
        assert s.expires_at < utcnow() + timedelta(days=31)


def test_overlong_password_is_a_clean_error_not_a_crash(guest):
    """A2: bcrypt>=5 raises on >72 bytes."""
    pw = "a" * 80
    r = guest.post("/settings/add-credentials", data={"email": "a@b.co", "password": pw, "confirm_password": pw})
    assert r.status_code == 400 and "72 bytes" in r.text
    register(guest, email="a@b.co")
    r = make_client().post("/login", data={"email": "a@b.co", "password": pw})
    assert r.status_code == 401


def test_email_is_normalized(guest):
    register(guest, email="  Hero@Example.COM ")
    with SessionLocal() as db:
        assert db.query(User).filter(User.email == "hero@example.com").count() == 1
    r = make_client().post(
        "/login", data={"email": "HERO@example.com", "password": "correct horse"}, follow_redirects=False
    )
    assert r.status_code == 303


def test_invalid_email_rejected(guest):
    r = guest.post(
        "/settings/add-credentials", data={"email": "nope", "password": "x" * 8, "confirm_password": "x" * 8}
    )
    assert r.status_code == 400


def test_duplicate_email_rejected(guest):
    register(guest)
    other = make_guest()
    r = other.post(
        "/settings/add-credentials",
        data={"email": "HERO@example.com", "password": "x" * 8, "confirm_password": "x" * 8},
    )
    assert r.status_code == 400 and "already in use" in r.text


def test_credentials_cannot_be_overwritten(guest):
    """A4: a stolen session must not be able to replace email/password."""
    register(guest)
    r = guest.post(
        "/settings/add-credentials",
        data={"email": "thief@example.com", "password": "x" * 8, "confirm_password": "x" * 8},
    )
    assert r.status_code == 409


def test_change_password_requires_current_and_revokes_other_sessions(guest):
    email, password = register(guest)
    other_device = make_client()
    other_device.post("/login", data={"email": email, "password": password})

    r = guest.post(
        "/settings/change-password",
        data={"current_password": "wrong pass", "new_password": "n" * 10, "confirm_password": "n" * 10},
    )
    assert r.status_code == 400

    r = guest.post(
        "/settings/change-password",
        data={"current_password": password, "new_password": "n" * 10, "confirm_password": "n" * 10},
    )
    assert r.status_code == 200
    assert guest.get("/", follow_redirects=False).status_code == 200
    assert other_device.get("/", follow_redirects=False).status_code == 303
    assert (
        make_client().post("/login", data={"email": email, "password": "n" * 10}, follow_redirects=False).status_code
        == 303
    )


def test_logout_other_devices(guest):
    email, password = register(guest)
    other_device = make_client()
    other_device.post("/login", data={"email": email, "password": password})
    guest.post("/settings/logout-others")
    assert other_device.get("/", follow_redirects=False).status_code == 303
    assert guest.get("/", follow_redirects=False).status_code == 200


def test_login_is_rate_limited_per_email(guest):
    """A3"""
    email, password = register(guest)
    attacker = make_client()
    for _ in range(5):
        assert attacker.post("/login", data={"email": email, "password": "wrong pass"}).status_code == 401
    r = attacker.post("/login", data={"email": email, "password": password})
    assert r.status_code == 429


def test_guest_creation_is_rate_limited(client):
    """A10"""
    codes = []
    for _ in range(11):
        c = make_client()
        codes.append(c.post("/welcome/guest", follow_redirects=False).status_code)
    assert codes[:10] == [303] * 10 and codes[10] == 429


def test_second_guest_click_reuses_identity(guest):
    token = guest.cookies.get("dq_session")
    guest.post("/welcome/guest", follow_redirects=False)
    assert guest.cookies.get("dq_session") == token


def test_purge_removes_unreachable_guests_only(guest, clock):
    start_quest(guest)
    registered = make_guest()
    register(registered, email="keep@example.com")
    with SessionLocal() as db:
        db.query(Session).delete()  # everyone's sessions gone
        db.commit()
    purge_stale_sessions_and_guests()
    with SessionLocal() as db:
        users = db.query(User).all()
        assert [u.email for u in users] == ["keep@example.com"]
