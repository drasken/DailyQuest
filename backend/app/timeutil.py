"""Time helpers shared by the session layer and the game routes."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Set by static/app.js on every page load (the browser's IANA timezone name,
# e.g. "Europe/Rome"). The game's day boundary is the *user's* midnight, not
# the server's.
TIMEZONE_COOKIE_NAME = "dq_tz"


def utcnow() -> datetime:
    """Current UTC time as a naive datetime.

    SQLite has no timezone-aware storage: an aware value comes back naive on
    read and comparisons would raise. Everything is stored naive-but-UTC.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def user_timezone(request) -> ZoneInfo:
    """The browser's timezone from its cookie, falling back to UTC if the
    cookie is missing or not a valid IANA name (it's client-controlled)."""
    name = request.cookies.get(TIMEZONE_COOKIE_NAME, "")
    if not name or len(name) > 64:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def local_today(request) -> date:
    """Today's date in the user's own timezone."""
    return datetime.now(user_timezone(request)).date()
