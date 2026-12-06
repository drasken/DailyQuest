import uuid
from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:  # relationship targets, imported for type checkers only (no import cycle)
    from app.models.character import Character
    from app.models.session import Session


class User(Base):
    """An account. Starts anonymous (a Guest: no email, no password); setting
    email + password_hash upgrades it in place to a registered account."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    # Always stored normalized (stripped, lowercase) — see app/security.py.
    email: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)

    characters: Mapped[list["Character"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    sessions: Mapped[list["Session"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def is_registered(self) -> bool:
        return self.password_hash is not None
