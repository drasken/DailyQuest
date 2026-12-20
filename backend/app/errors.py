"""Error responses people can read: an HTML page for normal navigation, a short
text fragment for htmx requests (app.js shows its own notice for those), and
FastAPI's default behaviour for redirects raised as HTTPException."""

import logging

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.security import PasswordCheckBusy
from app.security_middleware import NO_STORE, SECURITY_HEADERS
from app.templates_config import templates

log = logging.getLogger("dailyquest.errors")

_TITLES = {
    400: "Bad request",
    403: "Not allowed",
    404: "Not found",
    405: "Not allowed",
    409: "Already done",
    413: "Too much text",
    422: "Invalid input",
    429: "Slow down",
    500: "Something went wrong",
    503: "Unavailable",
}

# Shown instead of the exception's own detail for these codes, so internals
# (field names, validation messages) never reach the page.
_GENERIC_MESSAGES = {
    404: "This page doesn't exist, or it isn't yours.",
    405: "That action isn't available here.",
    413: "The request was too large.",
    422: "Some of the submitted data wasn't valid.",
    500: "An unexpected error happened. It has been logged; please try again later.",
}


def _is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


def error_response(request: Request, status_code: int, message: str | None = None):
    title = _TITLES.get(status_code, "Error")
    text = _GENERIC_MESSAGES.get(status_code) or message or title
    if _is_htmx(request):
        return PlainTextResponse(text, status_code=status_code)
    return templates.TemplateResponse(
        request, "error.html", {"title": title, "message": text, "status_code": status_code}, status_code=status_code
    )


async def _http_exception(request: Request, exc: StarletteHTTPException):
    if exc.status_code < 400:
        # e.g. get_current_user's 303 to /welcome: keep the Location header.
        return await http_exception_handler(request, exc)
    detail = exc.detail if isinstance(exc.detail, str) else None
    response = error_response(request, exc.status_code, detail)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _validation_error(request: Request, exc: RequestValidationError):
    return error_response(request, 422)


async def _password_check_busy(request: Request, exc: PasswordCheckBusy):
    log.warning("password check refused: too many in progress")
    response = error_response(request, 503, "The server is busy. Please try again in a moment.")
    response.headers["retry-after"] = "5"
    return response


async def _unhandled(request: Request, exc: Exception):
    """Runs inside Starlette's outermost ServerErrorMiddleware, i.e. *outside*
    SecurityMiddleware, so it adds the security headers itself. The exception
    is re-raised by Starlette afterwards and logged by uvicorn."""
    response = error_response(request, 500)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    response.headers.setdefault("cache-control", NO_STORE)
    return response


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(PasswordCheckBusy, _password_check_busy)
    app.add_exception_handler(Exception, _unhandled)
