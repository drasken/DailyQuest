"""Browser-facing hardening: CSRF protection, request size limit and
security headers."""

import logging
from urllib.parse import urlsplit

from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse

log = logging.getLogger("dailyquest.security")

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# The largest legitimate body is the new-quest form (~3.5 KB of text at the
# field limits). Anything far beyond that is refused before it's parsed.
MAX_BODY_BYTES = 64 * 1024


class BodyTooLarge(HTTPException):
    """An HTTPException so FastAPI's form parsing lets it through unchanged
    (it turns other exceptions raised while reading the body into a 400)."""

    def __init__(self):
        super().__init__(status_code=413, detail="Request body too large")


# Strict policy: every script, style and asset comes from our own origin.
# This is why templates contain no inline <script> or on*= attributes and why
# htmx runs with allowEval/includeIndicatorStyles off (see base.html).
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "manifest-src 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "object-src 'none'",
    ]
)

SECURITY_HEADERS = {
    "content-security-policy": CONTENT_SECURITY_POLICY,
    "x-frame-options": "DENY",  # legacy twin of frame-ancestors
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "cross-origin-opener-policy": "same-origin",
}
HSTS = "max-age=31536000"

# Caching. Pages show personal data (journal, email): never store them, so
# Back after logout on a shared device shows nothing and a future CDN
# "cache everything" rule can't serve one user's page to another.
NO_STORE = "no-store"
# Static files referenced with ?v=<content hash> (templates_config.static_url)
# never change under the same URL.
STATIC_VERSIONED = "public, max-age=31536000, immutable"
# Other static files (manifest.json, the icons it lists): revalidate each time
# (cheap: StaticFiles answers 304 via ETag / Last-Modified).
STATIC_UNVERSIONED = "no-cache"


def cache_policy(scope, status: int) -> str:
    if scope["path"].startswith("/static/") and status < 400:  # never cache a 404 for a year
        query = scope.get("query_string", b"").decode("latin-1")
        return STATIC_VERSIONED if any(part.startswith("v=") for part in query.split("&")) else STATIC_UNVERSIONED
    return NO_STORE


def is_cross_site_request(headers: Headers) -> bool:
    """Decide whether a state-changing request came from another site.

    Modern browsers send Sec-Fetch-Site; anything but same-origin is refused.
    That also blocks *same-site* attackers (other subdomains of the domain
    the app is hosted on), which SameSite=Lax cookies alone don't. Older
    browsers fall back to comparing Origin with Host. Requests with neither
    header (non-browser clients) can't carry a victim's cookies and pass.
    """
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site not in ("same-origin", "none")

    origin = headers.get("origin")
    if origin is None:
        return False
    if origin == "null":
        return True
    allowed_hosts = {headers.get("host"), headers.get("x-forwarded-host")} - {None}
    return urlsplit(origin).netloc not in allowed_hosts


class SecurityMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        if scope["method"] not in SAFE_METHODS and is_cross_site_request(headers):
            log.warning("cross-site %s %s refused", scope["method"], scope["path"])
            await self._refuse(scope, receive, send, "Cross-site request refused.", 403)
            return

        declared = headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
            log.warning("body too large (declared %s bytes) on %s %s", declared, scope["method"], scope["path"])
            await self._refuse(scope, receive, send, "Request body too large.", 413)
            return

        await self.app(scope, _limit_body(receive), self._with_headers(scope, send))

    async def _refuse(self, scope, receive, send, text: str, status_code: int):
        response = PlainTextResponse(text, status_code=status_code)
        await response(scope, receive, self._with_headers(scope, send))

    @staticmethod
    def _with_headers(scope, send):
        async def wrapped(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                headers.setdefault("cache-control", cache_policy(scope, message["status"]))
                if scope.get("scheme") == "https":
                    headers.setdefault("strict-transport-security", HSTS)
            await send(message)

        return wrapped


def _limit_body(receive):
    """Enforce MAX_BODY_BYTES on bodies without a Content-Length (chunked)."""
    received = 0

    async def limited():
        nonlocal received
        message = await receive()
        if message["type"] == "http.request":
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES:
                log.warning("body too large (streamed > %d bytes)", MAX_BODY_BYTES)
                raise BodyTooLarge()
        return message

    return limited
