from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:  # relationship targets, imported for type checkers only (no import cycle)
    from app.models.user import User


class Session(Base):
    """A server-side login session.

    The browser's HttpOnly cookie holds a random token; only its SHA-256
    (`token_hash`) is stored, so a leaked database or backup can't be used to
    hijack sessions. Lifetime rules live in app/session_middleware.py.
    """

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)

    user: Mapped["User"] = relationship(back_populates="sessions")
