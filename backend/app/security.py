"""Credential, token and rate-limit helpers. No FastAPI/DB imports here, so
everything is unit-testable in isolation."""

import hashlib
import re
import secrets
import threading
import time
from collections import defaultdict, deque

import bcrypt

# --- Session tokens --------------------------------------------------------


def new_session_token() -> str:
    """A fresh 256-bit random token for the session cookie."""
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """What gets stored in the DB instead of the token itself. A fast hash is
    right here (unlike passwords): the token is already high-entropy random."""
    return hashlib.sha256(token.encode()).hexdigest()


# --- Passwords -------------------------------------------------------------

PASSWORD_MIN_LENGTH = 8
# bcrypt only uses the first 72 bytes, and bcrypt>=5 raises ValueError beyond
# that instead of silently truncating. Enforce it up front with a clear error.
PASSWORD_MAX_BYTES = 72


def password_problem(password: str) -> str | None:
    """A user-facing reason the password is unacceptable, or None if OK."""
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    if len(password.encode()) > PASSWORD_MAX_BYTES:
        return f"Password must be at most {PASSWORD_MAX_BYTES} bytes (shorter, or fewer special characters)."
    return None


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


# Used when the email doesn't exist, so a failed login costs the same time
# either way and response timing doesn't reveal which emails are registered.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def verify_password(password: str, password_hash: str | None) -> bool:
    """Constant-work check: always runs one bcrypt comparison."""
    candidate = password.encode()
    if len(candidate) > PASSWORD_MAX_BYTES:
        # Can never match a stored hash (we refuse to create such passwords);
        # still do the work so timing stays uniform.
        bcrypt.checkpw(b"x", _DUMMY_HASH.encode())
        return False
    if password_hash is None:
        bcrypt.checkpw(candidate, _DUMMY_HASH.encode())
        return False
    return bcrypt.checkpw(candidate, password_hash.encode())


# --- Emails ----------------------------------------------------------------

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def is_plausible_email(email: str) -> bool:
    """Shape check only; there's no email verification flow."""
    return len(email) <= 255 and _EMAIL_RE.match(email) is not None


# --- Rate limiting ---------------------------------------------------------


class RateLimiter:
    """Sliding-window counter kept in process memory.

    Good enough for this deployment (one process, one container). If the app
    ever runs several workers/replicas, this must move to shared storage.
    """

    def __init__(self, max_events: int, window_seconds: float):
        self.max_events = max_events
        self.window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()  # sync routes run in a threadpool

    def _prune(self, key: str, now: float) -> deque[float]:
        events = self._events[key]
        while events and events[0] <= now - self.window:
            events.popleft()
        if not events:
            del self._events[key]
            return deque()
        return events

    def is_limited(self, key: str) -> bool:
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.max_events

    # Above this many tracked keys, sweep out expired ones so that an attacker
    # cycling through random emails can't grow memory without bound.
    MAX_TRACKED_KEYS = 10_000

    def hit(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            if len(self._events) >= self.MAX_TRACKED_KEYS:
                for stale in list(self._events):
                    self._prune(stale, now)
            self._events[key].append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


# Failed logins: per account and per client IP.
login_failures_by_email = RateLimiter(max_events=5, window_seconds=15 * 60)
login_failures_by_ip = RateLimiter(max_events=20, window_seconds=15 * 60)
# Guest account creation per client IP (each one is a new DB user).
guest_creations_by_ip = RateLimiter(max_events=10, window_seconds=60 * 60)

ALL_LIMITERS = (login_failures_by_email, login_failures_by_ip, guest_creations_by_ip)


def client_ip(request) -> str:
    # Behind the Cloudflare Tunnel, uvicorn's --proxy-headers already rewrites
    # request.client from X-Forwarded-For (see Dockerfile).
    return request.client.host if request.client else "unknown"
