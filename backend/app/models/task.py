import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:  # relationship targets, imported for type checkers only (no import cycle)
    from app.models.daily_quest import DailyQuest


class Task(Base):
    """One of the 10 user-defined tasks belonging to a Daily Quest."""

    __tablename__ = "tasks"
    __table_args__ = (CheckConstraint("position BETWEEN 0 AND 9", name="position_range"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    daily_quest_id: Mapped[str] = mapped_column(ForeignKey("daily_quests.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(String)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer)  # 0-9, display/entry order

    daily_quest: Mapped["DailyQuest"] = relationship(back_populates="tasks")
