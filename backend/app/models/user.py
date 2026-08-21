import uuid

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class User(Base):
    """An account. Identified by a session cookie (see routes/deps.py and
    models/session.py) — anonymous by default; email/password are only set
    if the user opts in later to a cross-device login upgrade (not yet built)."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)

    characters: Mapped[list["Character"]] = relationship(back_populates="user")
