import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Session(Base):
    """An opaque server-side session token, carried by an HttpOnly cookie.

    Anonymous sessions get a long expiry (see routes/deps.py) since there's no
    password to re-authenticate with if one lapses; registered-account
    sessions (once login exists) would use a shorter, re-loggable TTL.
    """

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)

    user: Mapped["User"] = relationship()
