import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# status: "active" | "completed" | "failed"


class MainQuest(Base):
    """A 28-day / 4 Sub-Quest run. One active per Character at a time."""

    __tablename__ = "main_quests"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    character_id: Mapped[str] = mapped_column(ForeignKey("characters.id"), index=True)
    objective: Mapped[str] = mapped_column(String)
    major_award: Mapped[str] = mapped_column(String)
    minor_award: Mapped[str] = mapped_column(String)
    start_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String, default="active")

    character: Mapped["Character"] = relationship(back_populates="main_quests")
    daily_quests: Mapped[list["DailyQuest"]] = relationship(back_populates="main_quest")
    sub_quest_results: Mapped[list["SubQuestResult"]] = relationship(back_populates="main_quest")
