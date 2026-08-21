from fastapi import Request

from app.models.user import User


def get_current_user(request: Request) -> User:
    """The session middleware (see app/session_middleware.py) already resolved
    the user for this request and stashed it on request.state — route
    handlers just read it back. Cookie lifecycle (creating/refreshing the
    session, setting the Set-Cookie header) is owned entirely by that
    middleware, not here: FastAPI only merges a dependency's response.set_cookie()
    onto the final response when a route returns a plain dict/model — every
    route in this app returns a TemplateResponse/RedirectResponse directly, so
    a dependency-based approach silently fails to set the cookie. Middleware
    wraps the true outgoing response regardless of its type, so it's the
    correct tool here.
    """
    return request.state.user
