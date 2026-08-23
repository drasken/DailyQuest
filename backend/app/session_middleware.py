from datetime import datetime, timedelta, timezone

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import RedirectResponse

from app.db import SessionLocal
from app.models.session import Session
from app.models.user import User

SESSION_COOKIE_NAME = "dq_session"

# There's no password to re-authenticate with if an anonymous (Guest) session's
# cookie expires, so it gets a long lifetime (refreshed on every visit) rather
# than a short security TTL. A registered account has a real credential to
# re-login with, so its session can safely be shorter-lived.
ANONYMOUS_SESSION_TTL = timedelta(days=365)
REGISTERED_SESSION_TTL = timedelta(days=30)

# Requests allowed through without an established session — everything else
# is redirected to the landing page. Keep this list in sync with routes/auth.py.
PUBLIC_PATHS = {"/welcome", "/welcome/guest", "/login", "/health"}
PUBLIC_PREFIXES = ("/static/",)


def utcnow() -> datetime:
    # SQLite has no native timezone-aware storage — a value written as
    # aware comes back naive on read, so comparisons would raise. Working
    # consistently in naive-but-UTC datetimes throughout avoids that.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def session_ttl_for(user: User) -> timedelta:
    return REGISTERED_SESSION_TTL if user.password_hash else ANONYMOUS_SESSION_TTL


def create_session(db, user: User) -> Session:
    session = Session(user_id=user.id, expires_at=utcnow() + session_ttl_for(user))
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def set_session_cookie(response, session: Session) -> None:
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session.id,
        max_age=int(session_ttl_for(session.user).total_seconds()),
        httponly=True,
        samesite="lax",
    )


def _is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or any(path.startswith(p) for p in PUBLIC_PREFIXES)


class SessionMiddleware(BaseHTTPMiddleware):
    """Resolves the current session (if any) and stashes the user on
    request.state.user. Unlike Phase 3's version, this no longer silently
    creates an anonymous session for every request — Guest access is now an
    explicit action (POST /welcome/guest, see routes/auth.py). A request with
    no valid session is redirected to the landing page unless its path is
    public. See app/routes/deps.py for why cookie-setting has to happen here
    rather than in a plain FastAPI dependency."""

    async def dispatch(self, request, call_next):
        db = SessionLocal()
        session = None
        try:
            token = request.cookies.get(SESSION_COOKIE_NAME)
            if token:
                session = db.query(Session).filter(Session.id == token).first()
                if session is not None and session.expires_at <= utcnow():
                    db.delete(session)
                    db.commit()
                    session = None
            request.state.user = session.user if session else None
        finally:
            db.close()

        if session is None and not _is_public(request.url.path):
            return RedirectResponse("/welcome", status_code=303)

        response = await call_next(request)

        if session is not None:
            # Refresh the cookie's expiry on every visit so an active session
            # doesn't lapse just from ordinary use.
            set_session_cookie(response, session)
        return response
