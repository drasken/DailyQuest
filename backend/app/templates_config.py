import hashlib
import os
from datetime import date
from functools import lru_cache
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app import __version__, security
from app.session_middleware import GUEST_RETENTION_DAYS

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

STATIC_DIR = Path(__file__).parent / "static"


@lru_cache(maxsize=64)
def _static_digest(path: str, mtime_ns: int) -> str:
    return hashlib.sha256((STATIC_DIR / path).read_bytes()).hexdigest()[:12]


def static_url(path: str) -> str:
    """URL of a file in app/static/ with a content hash, e.g.
    /static/style.css?v=3f2a9c1b0d4e. The browser may cache it for a year
    (see SecurityMiddleware): a changed file gets a new URL, so nobody runs
    a stale app.js against new HTML after a deploy. Keyed on mtime too, so
    edits show up in development without a restart."""
    mtime_ns = (STATIC_DIR / path).stat().st_mtime_ns
    return f"/static/{path}?v={_static_digest(path, mtime_ns)}"


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """{{ 3 | plural("Gold Coin") }} -> "3 Gold Coins"; 1 -> "1 Gold Coin"."""
    return f"{count} {singular if count == 1 else (plural_form or singular + 's')}"


def long_date(day: date) -> str:
    """{{ day | long_date }} -> "Friday 18 December"."""
    return f"{day:%A} {day.day} {day:%B}"


def weekday(day: date) -> str:
    """{{ day | weekday }} -> "Friday"."""
    return f"{day:%A}"


templates.env.filters["plural"] = plural
templates.env.filters["long_date"] = long_date
templates.env.filters["weekday"] = weekday

# Available in every template.
templates.env.globals["static_url"] = static_url
templates.env.globals["app_version"] = __version__
templates.env.globals["guest_retention_days"] = GUEST_RETENTION_DAYS
# A function, so it reads DQ_SIGNUP (security.SIGNUP_MODE) at render time.
templates.env.globals["signup_open"] = lambda: security.SIGNUP_MODE != "closed"
# Where testers send feedback and privacy requests (an email address). Unset →
# pages say to contact the person who invited them.
templates.env.globals["contact_email"] = os.environ.get("DQ_CONTACT_EMAIL", "").strip() or None
