from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.user import User


def get_current_user(
    x_device_token: str = Header(alias="X-Device-Token"),
    db: Session = Depends(get_db),
) -> User:
    """Look up the User for this device token, creating one if it's new.

    MVP simplification: the token is trusted as an opaque bearer identifier
    with no signing — there's no password to protect yet, so a signed JWT
    adds no real security value until the email/password upgrade path
    exists (see CLAUDE.md).
    """
    if not x_device_token.strip():
        raise HTTPException(status_code=400, detail="A non-empty X-Device-Token header is required")

    user = db.query(User).filter(User.device_token == x_device_token).first()
    if user is None:
        user = User(device_token=x_device_token)
        db.add(user)
        db.commit()
        db.refresh(user)
    return user
