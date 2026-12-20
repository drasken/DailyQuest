import logging
import threading

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app import security
from app.db import get_db
from app.models.character import Character
from app.models.invite import Invite
from app.models.session import Session
from app.models.user import User
from app.routes.deps import get_current_user, get_optional_user
from app.security import client_ip, hash_session_token
from app.session_middleware import (
    clear_session_cookie,
    create_session,
    delete_session,
    session_ttl,
    set_session_cookie,
)
from app.templates_config import templates
from app.timeutil import utcnow

router = APIRouter()
log = logging.getLogger("dailyquest.auth")

# Serialises "count users, then insert one" so concurrent guest creations
# can't overshoot MAX_USERS (single process, see security.RateLimiter).
_user_cap_lock = threading.Lock()


def _signed_in_response(request: Request, db: DBSession, user: User, response) -> None:
    """Replace this browser's session with a fresh one for `user` (session
    rotation: a new token whenever the identity or privilege changes)."""
    delete_session(db, request.state.session_token)
    token = create_session(db, user)
    set_session_cookie(response, request, token, session_ttl(user))


def _guest_has_progress(db: DBSession, user: User | None) -> bool:
    return (
        user is not None
        and not user.is_registered
        and db.query(Character.id).filter(Character.user_id == user.id).first() is not None
    )


# --- Landing / Guest -------------------------------------------------------


@router.get("/welcome")
def welcome(request: Request, user: User | None = Depends(get_optional_user)):
    if user is not None:
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "welcome.html", {})


@router.post("/welcome/guest")
def continue_as_guest(request: Request, db: DBSession = Depends(get_db)):
    if request.state.user_id is not None:
        return RedirectResponse("/", status_code=303)  # already has an identity

    ip = client_ip(request)
    ip_key = security.rate_limit_key(ip)
    if not security.guest_creations_by_ip.try_acquire(ip_key):
        log.warning("guest creation rate-limited ip=%s", ip)
        return templates.TemplateResponse(
            request,
            "welcome.html",
            {"error": "Too many new guests from this network. Try again later."},
            status_code=429,
        )
    with _user_cap_lock:
        if db.scalar(select(func.count(User.id))) >= security.MAX_USERS:
            security.guest_creations_by_ip.release(ip_key)
            log.warning("guest creation refused: user cap %d reached", security.MAX_USERS)
            return templates.TemplateResponse(
                request,
                "welcome.html",
                {"error": "No new players can join right now. Please try again later."},
                status_code=503,
            )
        user = User()
        db.add(user)
        db.commit()  # inside the lock: the next request's count must see this row
    log.info("guest created user=%s ip=%s", user.id, ip)
    response = RedirectResponse("/", status_code=303)
    set_session_cookie(response, request, create_session(db, user), session_ttl(user))
    return response


# --- Create account (invite code) --------------------------------------------

BAD_INVITE = "That invite code doesn't work. Check it, or ask for a new one."
EMAIL_TAKEN = "An account with this email already exists. Log in instead."


def _signup_page(request: Request, status_code=200, error=None, email="", invite_code=""):
    return templates.TemplateResponse(
        request,
        "signup.html",
        {
            "closed": security.SIGNUP_MODE == "closed",
            "error": error,
            "email": email,
            "invite_code": invite_code,
        },
        status_code=status_code,
    )


@router.get("/signup")
def signup_form(request: Request, user: User | None = Depends(get_optional_user)):
    if user is not None and user.is_registered:
        return RedirectResponse("/", status_code=303)
    return _signup_page(request)


@router.post("/signup")
def signup(
    request: Request,
    email: str = Form(..., max_length=255),
    password: str = Form(..., max_length=255),
    confirm_password: str = Form(..., max_length=255),
    invite_code: str = Form(..., max_length=40),
    db: DBSession = Depends(get_db),
):
    """Create a registered account with a personal invite code, then sign in.

    Order matters: form problems first (they reveal nothing), then the code
    (limited per connection), and only then whether the email is taken, so
    only someone holding a valid code can learn that. The code is spent in
    the same transaction that creates the user, by a conditional UPDATE: two
    requests with one code can't both succeed.
    """
    if security.SIGNUP_MODE == "closed":
        return _signup_page(request, 403)

    email = security.normalize_email(email)
    typed_code = invite_code.strip()

    def page(status_code, error):
        return _signup_page(request, status_code, error, email=email, invite_code=typed_code)

    if not security.is_plausible_email(email):
        return page(400, "Enter a valid email address.")
    if password != confirm_password:
        return page(400, "The two passwords don't match.")
    problem = security.password_problem(password)
    if problem:
        return page(400, problem)

    ip = client_ip(request)
    ip_key = security.rate_limit_key(ip)
    # A slot per attempt, taken before the lookup; a good code gives it back.
    if not security.invite_failures_by_ip.try_acquire(ip_key):
        log.warning("sign-up rate-limited (invite codes) ip=%s", ip)
        return page(429, "Too many attempts. Wait an hour and try again.")
    code_hash = security.hash_invite_code(typed_code)
    invite = db.scalars(
        select(Invite).where(Invite.code_hash == code_hash, Invite.used_at.is_(None), Invite.cancelled_at.is_(None))
    ).first()
    if invite is None:
        log.warning("sign-up: invite code refused ip=%s", ip)
        return page(400, BAD_INVITE)
    security.invite_failures_by_ip.release(ip_key)

    if db.scalar(select(User.id).where(User.email == email)) is not None:
        return page(400, EMAIL_TAKEN)  # the code isn't spent

    if not security.signups_by_ip.try_acquire(ip_key):
        log.warning("sign-up rate-limited (accounts) ip=%s", ip)
        return page(429, "Too many new accounts from this network. Try again later.")
    try:
        password_hash = security.hash_password(password)  # slow: outside the lock
    except security.PasswordCheckBusy:  # not an attempt: give the slot back
        security.signups_by_ip.release(ip_key)
        raise

    with _user_cap_lock:
        if db.scalar(select(func.count(User.id))) >= security.MAX_USERS:
            security.signups_by_ip.release(ip_key)
            log.warning("sign-up refused: user cap %d reached", security.MAX_USERS)
            return page(503, "No new players can join right now. Please try again later.")
        user = User(email=email, password_hash=password_hash)
        db.add(user)
        try:
            db.flush()  # the user's id, for the invite
            spent = db.execute(
                update(Invite)
                .where(Invite.id == invite.id, Invite.used_at.is_(None), Invite.cancelled_at.is_(None))
                .values(used_at=utcnow(), used_by=user.id)
            )
            if spent.rowcount != 1:  # used or cancelled meanwhile
                db.rollback()
                security.signups_by_ip.release(ip_key)
                return page(400, BAD_INVITE)
            db.commit()  # inside the lock: the next request's count must see this row
        except IntegrityError:  # the same email registered meanwhile
            db.rollback()
            security.signups_by_ip.release(ip_key)
            return page(400, EMAIL_TAKEN)

    log.info("account created user=%s invite=%d ip=%s", user.id, invite.id, ip)
    response = RedirectResponse("/", status_code=303)
    _signed_in_response(request, db, user, response)
    return response


# --- Log in / out ----------------------------------------------------------


def _login_page(request: Request, db: DBSession, user: User | None, error: str | None = None, status_code=200):
    return templates.TemplateResponse(
        request,
        "login.html",
        {"error": error, "guest_has_progress": _guest_has_progress(db, user)},
        status_code=status_code,
    )


@router.get("/login")
def login_form(request: Request, user: User | None = Depends(get_optional_user), db: DBSession = Depends(get_db)):
    if user is not None and user.is_registered:
        return RedirectResponse("/", status_code=303)
    return _login_page(request, db, user)


@router.post("/login")
def login(
    request: Request,
    email: str = Form(..., max_length=255),
    password: str = Form(..., max_length=255),
    current: User | None = Depends(get_optional_user),
    db: DBSession = Depends(get_db),
):
    email = security.normalize_email(email)
    ip = client_ip(request)
    ip_key = security.rate_limit_key(ip)
    # Each attempt takes a slot *before* the bcrypt check (see
    # RateLimiter.try_acquire); a failure keeps it, a success gives it back.
    if not security.acquire_all((security.login_failures_by_email, email), (security.login_failures_by_ip, ip_key)):
        log.warning("login rate-limited email=%s ip=%s", security.mask_email(email), ip)
        return _login_page(request, db, current, "Too many failed attempts. Wait 15 minutes and try again.", 429)

    user = db.query(User).filter(User.email == email).first()
    try:
        password_ok = security.verify_password(password, user.password_hash if user else None)
    except security.PasswordCheckBusy:  # not an attempt: give the slots back
        security.login_failures_by_email.release(email)
        security.login_failures_by_ip.release(ip_key)
        raise
    if not password_ok:
        log.warning("login failed email=%s ip=%s", security.mask_email(email), ip)
        return _login_page(request, db, current, "Invalid email or password.", 401)

    security.login_failures_by_email.reset(email)
    security.login_failures_by_ip.release(ip_key)
    log.info("login ok user=%s ip=%s", user.id, ip)
    response = RedirectResponse("/", status_code=303)
    # Any Guest session this browser had is dropped; its progress becomes
    # unreachable (the login page warns about this) and is purged later.
    _signed_in_response(request, db, user, response)
    return response


@router.post("/logout")
def logout(request: Request, db: DBSession = Depends(get_db)):
    delete_session(db, request.state.session_token)
    response = RedirectResponse("/welcome", status_code=303)
    clear_session_cookie(response, request)
    return response


# --- Settings: account -----------------------------------------------------


def _settings_page(request: Request, user: User, status_code=200, **context):
    return templates.TemplateResponse(request, "settings.html", {"user": user, **context}, status_code=status_code)


@router.post("/settings/add-credentials")
def add_credentials(
    request: Request,
    email: str = Form(..., max_length=255),
    password: str = Form(..., max_length=255),
    confirm_password: str = Form(..., max_length=255),
    user: User = Depends(get_current_user),
    db: DBSession = Depends(get_db),
):
    """Upgrade the current Guest to a registered account, in place."""
    if user.is_registered:
        # Changing existing credentials needs the current password: see change_password.
        return _settings_page(request, user, 409, error="This account already has login credentials.")

    email = security.normalize_email(email)
    error = None
    if not security.is_plausible_email(email):
        error = "Enter a valid email address."
    elif password != confirm_password:
        error = "Passwords do not match."
    else:
        error = security.password_problem(password)
    if error:
        return _settings_page(request, user, 400, error=error)

    # The in-use answer reveals whether an email is registered: limit how
    # often anyone can ask (shape errors above reveal nothing and don't count).
    ip = client_ip(request)
    ip_key = security.rate_limit_key(ip)
    if not security.acquire_all(
        (security.credential_checks_by_user, user.id), (security.credential_checks_by_ip, ip_key)
    ):
        log.warning("add credentials rate-limited user=%s ip=%s", user.id, ip)
        return _settings_page(request, user, 429, error="Too many attempts. Wait an hour and try again.")
    if db.query(User.id).filter(User.email == email).first() is not None:
        return _settings_page(request, user, 400, error="That email is already in use.")

    user.email = email
    user.password_hash = security.hash_password(password)
    try:
        db.commit()
    except IntegrityError:  # same email registered concurrently
        db.rollback()
        return _settings_page(request, user, 400, error="That email is already in use.")

    log.info("credentials added user=%s", user.id)
    response = _settings_page(request, user, notice="Credentials added. You can now log in on other devices.")
    _signed_in_response(request, db, user, response)  # new token with the registered-account lifetime
    return response


@router.post("/settings/change-password")
def change_password(
    request: Request,
    current_password: str = Form(..., max_length=255),
    new_password: str = Form(..., max_length=255),
    confirm_password: str = Form(..., max_length=255),
    user: User = Depends(get_current_user),
    db: DBSession = Depends(get_db),
):
    if not user.is_registered:
        return _settings_page(request, user, 409, error="Add login credentials first.")

    if not security.password_change_failures.try_acquire(user.id):
        log.warning("password change rate-limited user=%s", user.id)
        return _settings_page(request, user, 429, error="Too many failed attempts. Wait 15 minutes and try again.")
    try:
        password_ok = security.verify_password(current_password, user.password_hash)
    except security.PasswordCheckBusy:  # not an attempt: give the slot back
        security.password_change_failures.release(user.id)
        raise
    if not password_ok:
        log.warning("password change: wrong current password user=%s ip=%s", user.id, client_ip(request))
        return _settings_page(request, user, 400, error="Current password is incorrect.")
    security.password_change_failures.release(user.id)  # only wrong passwords count

    error = (
        "New passwords do not match." if new_password != confirm_password else security.password_problem(new_password)
    )
    if error:
        return _settings_page(request, user, 400, error=error)

    user.password_hash = security.hash_password(new_password)
    # A password change should lock out anyone else holding a session.
    db.query(Session).filter(Session.user_id == user.id).delete()
    db.commit()
    security.password_change_failures.reset(user.id)
    log.info("password changed user=%s", user.id)

    response = _settings_page(request, user, notice="Password changed. Other devices have been logged out.")
    _signed_in_response(request, db, user, response)
    return response


@router.post("/settings/logout-others")
def logout_other_devices(request: Request, user: User = Depends(get_current_user), db: DBSession = Depends(get_db)):
    current_hash = hash_session_token(request.state.session_token)
    db.query(Session).filter(Session.user_id == user.id, Session.token_hash != current_hash).delete()
    db.commit()
    log.info("logged out other devices user=%s", user.id)
    return _settings_page(request, user, notice="All other devices have been logged out.")
