"""Browser-facing hardening: CSRF protection and security headers."""

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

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

        if scope["method"] not in SAFE_METHODS and is_cross_site_request(Headers(scope=scope)):
            response = PlainTextResponse("Cross-site request refused.", status_code=403)
            await response(scope, receive, self._with_headers(scope, send))
            return

        await self.app(scope, receive, self._with_headers(scope, send))

    @staticmethod
    def _with_headers(scope, send):
        async def wrapped(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                if scope.get("scheme") == "https":
                    headers.setdefault("strict-transport-security", HSTS)
            await send(message)

        return wrapped
