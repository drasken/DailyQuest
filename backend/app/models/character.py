import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:  # relationship targets, imported for type checkers only (no import cycle)
    from app.models.main_quest import MainQuest
    from app.models.user import User


class Character(Base):
    """The Player Character (PC). One per user, reused across Main Quests so
    the level carries over (PDF ch.5: "Update the PC data")."""

    __tablename__ = "characters"
    __table_args__ = (
        CheckConstraint("hp BETWEEN 0 AND 3", name="hp_range"),
        CheckConstraint("level >= 1", name="level_positive"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(String, default="")
    level: Mapped[int] = mapped_column(Integer, default=1)
    hp: Mapped[int] = mapped_column(Integer, default=0)  # wounds (damage taken), 0-3

    user: Mapped["User"] = relationship(back_populates="characters")
    main_quests: Mapped[list["MainQuest"]] = relationship(
        back_populates="character", cascade="all, delete-orphan", passive_deletes=True
    )
