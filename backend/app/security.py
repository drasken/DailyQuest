"""Credential, token and rate-limit helpers. No FastAPI/DB imports here, so
everything is unit-testable in isolation."""

import hashlib
import ipaddress
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager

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


# Each bcrypt call costs ~0.2 s of CPU on purpose. Unbounded, a flood of logins
# uses every core and slows every page. At most PASSWORD_CHECKS_RUNNING run at
# once; up to PASSWORD_CHECKS_WAITING more wait their turn. Beyond that the
# request is refused at once (PasswordCheckBusy -> 503) instead of waiting:
# a waiting request holds one of the 40 worker threads, and a flood holding all
# of them would stall page loads too.
PASSWORD_CHECKS_RUNNING = 2
PASSWORD_CHECKS_WAITING = 8
_checks_running = threading.BoundedSemaphore(PASSWORD_CHECKS_RUNNING)
_checks_admitted = threading.BoundedSemaphore(PASSWORD_CHECKS_RUNNING + PASSWORD_CHECKS_WAITING)


class PasswordCheckBusy(Exception):
    """Too many password checks in progress; the caller should try again soon.
    Not a failed attempt: callers give back any rate-limit slot they took."""


@contextmanager
def _password_check_slot():
    if not _checks_admitted.acquire(blocking=False):
        raise PasswordCheckBusy
    try:
        with _checks_running:
            yield
    finally:
        _checks_admitted.release()


def hash_password(password: str) -> str:
    with _password_check_slot():
        return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


# Used when the email doesn't exist, so a failed login costs the same time
# either way and response timing doesn't reveal which emails are registered.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def verify_password(password: str, password_hash: str | None) -> bool:
    """Constant-work check: always runs one bcrypt comparison.
    Raises PasswordCheckBusy when too many checks are in progress."""
    candidate = password.encode()
    with _password_check_slot():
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


# --- Invite codes ------------------------------------------------------------

# Letters and digits without lookalikes (0/O, 1/I/L): 31 symbols, 12 of them
# per code = about 59 bits. With the attempt limits on sign-up, guessing one
# isn't realistic. Shown as K7QF-9M2X-TR4D.
INVITE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
INVITE_LENGTH = 12


def new_invite_code() -> str:
    raw = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_LENGTH))
    return "-".join(raw[i : i + 4] for i in range(0, INVITE_LENGTH, 4))


def normalize_invite_code(code: str) -> str:
    """What the player typed, made comparable: case, spaces and dashes don't matter."""
    return re.sub(r"[^0-9A-Z]", "", code.upper())


def hash_invite_code(code: str) -> str:
    """Stored instead of the code, like session tokens: a leaked database or
    backup holds no usable codes. A fast hash is enough for 59 random bits."""
    return hashlib.sha256(normalize_invite_code(code).encode()).hexdigest()


def is_plausible_email(email: str) -> bool:
    """Shape check only; there's no email verification flow."""
    return len(email) <= 255 and _EMAIL_RE.match(email) is not None


def mask_email(email: str) -> str:
    """For logs: enough to recognise a pattern, not to collect addresses.
    'rudy@example.com' -> 'r***@example.com'. The input is whatever the
    client typed, so control characters are replaced (no forged log lines)."""
    local, sep, domain = email.partition("@")
    masked = f"{local[:1]}***{sep}{domain[:100]}" if sep else "***"
    return "".join(c if c.isprintable() else "?" for c in masked)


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

    def _record(self, key: str, now: float) -> None:
        if len(self._events) >= self.MAX_TRACKED_KEYS:
            for stale in list(self._events):
                self._prune(stale, now)
        self._events[key].append(now)

    def hit(self, key: str) -> None:
        with self._lock:
            self._record(key, time.monotonic())

    def try_acquire(self, key: str) -> bool:
        """Check and record in one locked step: True if this attempt fits in
        the window (and is now counted), False if the limit is reached.

        Use this *before* slow work such as bcrypt. Checking with
        is_limited() and recording with hit() afterwards lets a burst of
        concurrent requests all pass the check before any is recorded.
        """
        with self._lock:
            now = time.monotonic()
            if len(self._prune(key, now)) >= self.max_events:
                return False
            self._record(key, now)
            return True

    def release(self, key: str) -> None:
        """Give back one slot taken by try_acquire (e.g. the attempt
        succeeded, or a second limiter refused it)."""
        with self._lock:
            events = self._events.get(key)
            if events:
                events.pop()
                if not events:
                    del self._events[key]

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


# Failed logins: per account and per client IP.
login_failures_by_email = RateLimiter(max_events=5, window_seconds=15 * 60)
login_failures_by_ip = RateLimiter(max_events=20, window_seconds=15 * 60)
# Wrong current password on the change-password form, per user.
password_change_failures = RateLimiter(max_events=5, window_seconds=15 * 60)
# Guest account creation per client IP (each one is a new DB user).
guest_creations_by_ip = RateLimiter(max_events=10, window_seconds=60 * 60)
# "Add credentials" attempts that reach the email-in-use check, per user and
# per IP: that check tells whether an email is registered, so probing it
# must be slow.
credential_checks_by_user = RateLimiter(max_events=5, window_seconds=60 * 60)
credential_checks_by_ip = RateLimiter(max_events=20, window_seconds=60 * 60)

# Sign-up, per client IP: wrong invite codes (a slot is taken before the
# lookup and given back when the code is good), and accounts created.
invite_failures_by_ip = RateLimiter(max_events=10, window_seconds=60 * 60)
signups_by_ip = RateLimiter(max_events=5, window_seconds=60 * 60)

ALL_LIMITERS = (
    login_failures_by_email,
    login_failures_by_ip,
    password_change_failures,
    guest_creations_by_ip,
    credential_checks_by_user,
    credential_checks_by_ip,
    invite_failures_by_ip,
    signups_by_ip,
)


def acquire_all(*pairs: tuple[RateLimiter, str]) -> bool:
    """try_acquire on several limiters; all or nothing. If one refuses, the
    slots already taken are released, so a refused attempt counts nowhere."""
    taken: list[tuple[RateLimiter, str]] = []
    for limiter, key in pairs:
        if not limiter.try_acquire(key):
            for done_limiter, done_key in taken:
                done_limiter.release(done_key)
            return False
        taken.append((limiter, key))
    return True


# Hard ceiling on the number of users, checked wherever a user row is created
# (sign-up, and "Continue as Guest" until Guests are removed): it bounds
# database growth even if a bot gets past the per-IP limits.
MAX_USERS = int(os.environ.get("DQ_MAX_USERS", "100"))

# Who may create an account (DQ_SIGNUP): "invite" = anyone with a personal
# invite code (the alpha), "closed" = nobody new, current players carry on
# (an emergency brake). "open" will come with email confirmation. Anything
# else counts as "closed": a typo in the setting must not open the doors.
SIGNUP_MODES = ("invite", "closed")


def signup_mode(setting: str) -> str:
    mode = setting.strip().lower()
    return mode if mode in SIGNUP_MODES else "closed"


SIGNUP_MODE = signup_mode(os.environ.get("DQ_SIGNUP", "invite"))


def client_ip(request) -> str:
    """The visitor's IP, as written in the logs.

    In production Caddy sits in front of the app and *replaces* any
    X-Forwarded-For the visitor sent with the address that really connected
    to it; uvicorn (--proxy-headers --forwarded-allow-ips "*") copies that
    header into request.client. This is trustworthy only because the app's
    port is published on 127.0.0.1, so Caddy is the only thing that can reach
    it: anyone who could talk to the app directly could forge the header.
    No header is read here on purpose (the old CF-Connecting-IP could be sent
    by anyone once Cloudflare was gone). Local runs see the socket address.

    Per-IP rate limits use rate_limit_key(client_ip(...)), not this value.
    """
    if not request.client:
        return "unknown"
    host = request.client.host
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host  # e.g. "testclient" under Starlette's TestClient
    if ip.version == 6 and ip.ipv4_mapped:  # ::ffff:1.2.3.4 is the IPv4 visitor 1.2.3.4
        ip = ip.ipv4_mapped
    return str(ip)


def rate_limit_key(ip: str) -> str:
    """The key per-IP rate limits count under.

    An IPv4 address is one connection. An IPv6 home or phone connection gets a
    whole /64 block (2**64 addresses) and can use a new address for every
    request, so counting full IPv6 addresses would make per-IP limits useless:
    the block is counted as one visitor instead. Logs keep the full address.
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.version == 6:
        return str(ipaddress.ip_network((addr, 64), strict=False))
    return str(addr)
