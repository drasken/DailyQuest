import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Task(Base):
    """One of the 10 user-defined tasks belonging to a Daily Quest."""

    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    daily_quest_id: Mapped[str] = mapped_column(ForeignKey("daily_quests.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(String)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer)  # 0-9, display/entry order

    daily_quest: Mapped["DailyQuest"] = relationship(back_populates="tasks")
