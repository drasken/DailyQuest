from datetime import datetime, timedelta, timezone

from starlette.middleware.base import BaseHTTPMiddleware

from app.db import SessionLocal
from app.models.session import Session
from app.models.user import User

SESSION_COOKIE_NAME = "dq_session"

# There's no password to re-authenticate with if an anonymous session's
# cookie expires, so it gets a long lifetime (refreshed on every visit)
# rather than a short security TTL. A future registered-account session
# would use a much shorter, re-loggable expiry instead.
ANONYMOUS_SESSION_TTL = timedelta(days=365)


def _utcnow() -> datetime:
    # SQLite has no native timezone-aware storage — a value written as
    # aware comes back naive on read, so comparisons would raise. Working
    # consistently in naive-but-UTC datetimes throughout avoids that.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SessionMiddleware(BaseHTTPMiddleware):
    """Resolves (or creates) the current user's session on every request and
    stashes it on request.state.user, then ensures the session cookie is set
    on the actual outgoing response — see app/routes/deps.py for why this
    can't be done as a plain FastAPI dependency."""

    async def dispatch(self, request, call_next):
        db = SessionLocal()
        try:
            token = request.cookies.get(SESSION_COOKIE_NAME)
            session = None
            if token:
                session = db.query(Session).filter(Session.id == token).first()
                if session is not None and session.expires_at <= _utcnow():
                    db.delete(session)
                    db.commit()
                    session = None

            if session is None:
                user = User()
                db.add(user)
                db.flush()
                session = Session(
                    user_id=user.id,
                    expires_at=_utcnow() + ANONYMOUS_SESSION_TTL,
                )
                db.add(session)
                db.commit()
                db.refresh(session)

            request.state.user = session.user
        finally:
            db.close()

        response = await call_next(request)

        # Refresh the cookie's expiry on every visit so an active anonymous
        # session effectively never lapses.
        response.set_cookie(
            SESSION_COOKIE_NAME,
            session.id,
            max_age=int(ANONYMOUS_SESSION_TTL.total_seconds()),
            httponly=True,
            samesite="lax",
        )
        return response
