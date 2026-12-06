import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app import security
from app.db import get_db
from app.models.character import Character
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

router = APIRouter()
log = logging.getLogger("dailyquest.auth")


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
    if security.guest_creations_by_ip.is_limited(ip):
        log.warning("guest creation rate-limited ip=%s", ip)
        return templates.TemplateResponse(
            request,
            "welcome.html",
            {"error": "Too many new guests from this network. Try again later."},
            status_code=429,
        )
    if db.scalar(select(func.count(User.id))) >= security.MAX_USERS:
        log.warning("guest creation refused: user cap %d reached", security.MAX_USERS)
        return templates.TemplateResponse(
            request,
            "welcome.html",
            {"error": "No new players can join right now. Please try again later."},
            status_code=503,
        )
    security.guest_creations_by_ip.hit(ip)

    user = User()
    db.add(user)
    db.flush()
    log.info("guest created user=%s ip=%s", user.id, ip)
    response = RedirectResponse("/", status_code=303)
    set_session_cookie(response, request, create_session(db, user), session_ttl(user))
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
    if security.login_failures_by_email.is_limited(email) or security.login_failures_by_ip.is_limited(ip):
        log.warning("login rate-limited email=%s ip=%s", security.mask_email(email), ip)
        return _login_page(request, db, current, "Too many failed attempts. Wait 15 minutes and try again.", 429)

    user = db.query(User).filter(User.email == email).first()
    if not security.verify_password(password, user.password_hash if user else None):
        security.login_failures_by_email.hit(email)
        security.login_failures_by_ip.hit(ip)
        log.warning("login failed email=%s ip=%s", security.mask_email(email), ip)
        return _login_page(request, db, current, "Invalid email or password.", 401)

    security.login_failures_by_email.reset(email)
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
    if error is None and db.query(User.id).filter(User.email == email).first() is not None:
        error = "That email is already in use."
    if error:
        return _settings_page(request, user, 400, error=error)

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

    if security.password_change_failures.is_limited(user.id):
        log.warning("password change rate-limited user=%s", user.id)
        return _settings_page(request, user, 429, error="Too many failed attempts. Wait 15 minutes and try again.")
    if not security.verify_password(current_password, user.password_hash):
        security.password_change_failures.hit(user.id)
        log.warning("password change: wrong current password user=%s ip=%s", user.id, client_ip(request))
        return _settings_page(request, user, 400, error="Current password is incorrect.")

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
