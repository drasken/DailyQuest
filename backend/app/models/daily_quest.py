import uuid
from datetime import date

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# status: "open" | "closed"


class DailyQuest(Base):
    """A single day (1-28) of a Main Quest: a mission plus up to 10 tasks."""

    __tablename__ = "daily_quests"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    main_quest_id: Mapped[str] = mapped_column(ForeignKey("main_quests.id"), index=True)
    day_number: Mapped[int] = mapped_column(Integer)  # 1-28
    date: Mapped[date] = mapped_column(Date)
    mission_text: Mapped[str] = mapped_column(String, default="")
    gold_coins_earned: Mapped[int] = mapped_column(Integer, default=0)
    hp_damage_taken: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String, default="open")

    main_quest: Mapped["MainQuest"] = relationship(back_populates="daily_quests")
    tasks: Mapped[list["Task"]] = relationship(back_populates="daily_quest", order_by="Task.position")
