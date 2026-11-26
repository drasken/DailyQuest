from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.user import User


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """The signed-in user, loaded through *this request's own* DB session so
    routes can mutate and commit it. (SessionMiddleware only resolves the
    user id; it never hands ORM objects across sessions.)

    Redirects to /welcome if there's no user — normally impossible on
    non-public paths, but e.g. an account deleted mid-request.
    """
    user = get_optional_user(request, db)
    if user is None:
        raise HTTPException(status_code=303, headers={"Location": "/welcome"})
    return user


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Like get_current_user, for public pages that adapt to a signed-in visitor."""
    user_id = getattr(request.state, "user_id", None)
    return db.get(User, user_id) if user_id else None
