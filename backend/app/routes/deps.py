from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.user import User


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Re-fetch the current user via *this request's own* DB session rather
    than returning the object the session middleware already loaded.

    The middleware (app/session_middleware.py) resolves the user using its
    own short-lived SessionLocal() instance, which is closed before the route
    even runs. Reading a scalar attribute (user.id) off that detached object
    is safe — SQLAlchemy retains already-loaded column values — but mutating
    it and committing via a route's own `db` session silently does nothing:
    the object isn't tracked by that session's unit of work, so the write
    never gets flushed. Hit this for real with the add-credentials route.
    Re-fetching here means whatever `get_current_user` returns is always
    safe to mutate and commit within the route that requested it.
    """
    return db.query(User).filter(User.id == request.state.user.id).first()
