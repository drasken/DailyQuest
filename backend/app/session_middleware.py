"""Session lifecycle: resolve the cookie to a user on every request, keep
active sessions alive, and send visitors without a session to /welcome.

Cookie-setting lives here rather than in a FastAPI dependency because
FastAPI only merges a dependency's `response.set_cookie()` into routes that
return plain data — every route here returns a TemplateResponse/Redirect.
"""

import logging
import os
from dataclasses import dataclass
from datetime import timedelta

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from app.db import SessionLocal
from app.models.session import Session
from app.models.user import User
from app.security import hash_session_token, new_session_token
from app.timeutil import utcnow

log = logging.getLogger("dailyquest.sessions")

SESSION_COOKIE_NAME = "dq_session"
# Over HTTPS the cookie carries the __Host- prefix: browsers then accept it
# only with Secure, Path=/ and no Domain, so a sibling subdomain can't plant
# or overwrite it ("cookie tossing"). Plain-HTTP LAN runs can't use it.
SECURE_SESSION_COOKIE_NAME = "__Host-" + SESSION_COOKIE_NAME

# A Guest has no password to log back in with, so its session is the only
# key to its data. It is renewed while in use and expires after this many
# days without a visit; the Guest is then deleted (purge_stale_sessions_and_guests),
# since nobody can reach its data any more. This is the retention period the
# privacy page states. A registered account can re-login at any time and is
# never purged.
GUEST_RETENTION_DAYS = int(os.environ.get("DQ_GUEST_RETENTION_DAYS", "30"))
ANONYMOUS_SESSION_TTL = timedelta(days=GUEST_RETENTION_DAYS)
REGISTERED_SESSION_TTL = timedelta(days=30)
# Renew expiry at most once per day per session (avoids a DB write per request).
REFRESH_INTERVAL = timedelta(days=1)

# Reachable without a session. Keep in sync with routes/auth.py.
PUBLIC_PATHS = {"/welcome", "/welcome/guest", "/login", "/signup", "/health", "/about", "/rules", "/privacy"}
# Bypass session handling completely (no DB lookup at all).
SKIP_PREFIXES = ("/static/",)


def session_ttl(user: User) -> timedelta:
    return REGISTERED_SESSION_TTL if user.is_registered else ANONYMOUS_SESSION_TTL


def create_session(db, user: User) -> str:
    """Persist a new session for `user`; returns the raw token for the cookie
    (only its hash is stored). Commits."""
    token = new_session_token()
    db.add(Session(token_hash=hash_session_token(token), user_id=user.id, expires_at=utcnow() + session_ttl(user)))
    db.commit()
    return token


def delete_session(db, token: str | None) -> None:
    """Remove the session behind `token`, if any. Commits."""
    if token:
        db.query(Session).filter(Session.token_hash == hash_session_token(token)).delete()
        db.commit()


def _is_https(request: Request) -> bool:
    return request.url.scheme == "https"


def session_cookie_name(request: Request) -> str:
    return SECURE_SESSION_COOKIE_NAME if _is_https(request) else SESSION_COOKIE_NAME


def set_session_cookie(response: Response, request: Request, token: str, ttl: timedelta) -> None:
    response.set_cookie(
        session_cookie_name(request),
        token,
        max_age=int(ttl.total_seconds()),
        path="/",
        httponly=True,
        samesite="lax",
        # Only over HTTPS (behind Caddy); plain-HTTP LAN dev still works.
        secure=_is_https(request),
    )


def clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        session_cookie_name(request), path="/", httponly=True, samesite="lax", secure=_is_https(request)
    )


@dataclass(frozen=True)
class _Resolved:
    user_id: str
    renewed_ttl: timedelta | None  # set if expiry was just extended → re-send cookie


def _resolve(token: str) -> _Resolved | None:
    """Blocking DB work; called from a worker thread."""
    with SessionLocal() as db:
        session = db.get(Session, hash_session_token(token))
        if session is None:
            return None
        now = utcnow()
        if session.expires_at <= now:
            db.delete(session)
            db.commit()
            return None
        ttl = session_ttl(session.user)
        renewed = None
        # Renew when due; also shorten a session that outlives the current TTL
        # (sessions created before a TTL was lowered, e.g. the old 365-day Guests).
        if session.expires_at < now + ttl - REFRESH_INTERVAL or session.expires_at > now + ttl:
            session.expires_at = now + ttl
            db.commit()
            renewed = ttl
        return _Resolved(user_id=session.user_id, renewed_ttl=renewed)


def _redirect_to_welcome(request: Request) -> Response:
    if request.headers.get("hx-request") == "true":
        # A 303 would be followed *inside* the htmx request and the landing
        # page swapped into a fragment slot; ask htmx for a full navigation.
        return Response(status_code=200, headers={"HX-Redirect": "/welcome"})
    return RedirectResponse("/welcome", status_code=303)


class SessionMiddleware:
    """Pure ASGI middleware (not BaseHTTPMiddleware): the session lookup runs
    in the threadpool so it never blocks the event loop, and static files
    skip it entirely.

    Sets `request.state.user_id` (None on public pages without a session) and
    `request.state.session_token` (raw token, needed by logout/login to
    revoke the current session). Routes get the User via
    routes/deps.get_current_user.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(SKIP_PREFIXES):
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        cookie_name = session_cookie_name(request)
        token = request.cookies.get(cookie_name)
        resolved = await run_in_threadpool(_resolve, token) if token else None

        state = scope.setdefault("state", {})
        state["user_id"] = resolved.user_id if resolved else None
        state["session_token"] = token if resolved else None

        if resolved is None and scope["path"] not in PUBLIC_PATHS:
            response = _redirect_to_welcome(request)
            if token:
                clear_session_cookie(response, request)  # stale/expired cookie
            await response(scope, receive, send)
            return

        if resolved is None or resolved.renewed_ttl is None:
            await self.app(scope, receive, send)
            return

        cookie_header = _cookie_header(request, token, resolved.renewed_ttl)

        async def send_with_renewed_cookie(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # If the route itself set or cleared the session cookie (login,
                # logout, credential changes), that decision wins.
                route_set_it = any(value.startswith(cookie_name + "=") for value in headers.getlist("set-cookie"))
                if not route_set_it:
                    headers.append("set-cookie", cookie_header)
            await send(message)

        await self.app(scope, receive, send_with_renewed_cookie)


def _cookie_header(request: Request, token: str, ttl: timedelta) -> str:
    scratch = Response()
    set_session_cookie(scratch, request, token, ttl)
    return scratch.headers["set-cookie"]


def purge_stale_sessions_and_guests() -> tuple[int, int]:
    """Housekeeping: drop expired sessions, then Guest users left with no
    session at all — nobody can ever reach their data again (no password to
    log in with). Registered users are never purged. Runs at startup and
    nightly (`python -m app.admin purge`, from deploy/backup.sh). Returns
    (expired sessions, deleted guests)."""
    with SessionLocal() as db:
        expired = db.query(Session).filter(Session.expires_at <= utcnow()).delete()
        orphan_guests = db.query(User).filter(User.password_hash.is_(None), ~User.sessions.any()).all()
        for user in orphan_guests:
            db.delete(user)  # cascades to characters, quests, days, tasks
        db.commit()
        log.info("purge: %d expired sessions, %d orphan guests", expired, len(orphan_guests))
        return expired, len(orphan_guests)
