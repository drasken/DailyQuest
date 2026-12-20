import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core import rules
from app.db import Base
from app.models.status import DailyQuestStatus, sql_in

if TYPE_CHECKING:  # relationship targets, imported for type checkers only (no import cycle)
    from app.models.main_quest import MainQuest
    from app.models.task import Task


class DailyQuest(Base):
    """A single day (1-28) of a Main Quest: a mission plus 10 tasks.

    Each day belongs to one calendar date, `quest_date`. It isn't stored: it
    follows from the Main Quest's start date and the day number, so it can't
    get out of step.

    The unique (main_quest_id, day_number) constraint is the last line of
    defense against a day being closed twice concurrently (which would
    otherwise create a duplicate next day).
    """

    __tablename__ = "daily_quests"
    __table_args__ = (
        UniqueConstraint("main_quest_id", "day_number"),
        CheckConstraint(f"status IN ({sql_in(DailyQuestStatus)})", name="status_valid"),
        CheckConstraint("day_number BETWEEN 1 AND 28", name="day_number_range"),
        CheckConstraint("tasks_completed IS NULL OR tasks_completed BETWEEN 0 AND 10", name="tasks_completed_range"),
        CheckConstraint("gold_coins_earned BETWEEN 0 AND 3", name="gold_range"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    main_quest_id: Mapped[str] = mapped_column(ForeignKey("main_quests.id", ondelete="CASCADE"), index=True)
    day_number: Mapped[int] = mapped_column(Integer)  # 1-28
    opened_on: Mapped[date] = mapped_column(Date)  # user's local date the row was created, NOT the day's own date
    status: Mapped[str] = mapped_column(String, default=DailyQuestStatus.OPEN)
    mission_text: Mapped[str] = mapped_column(String, default="")
    # Set when the day is closed:
    closed_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # user's local date when Close Day was pressed
    tasks_completed: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0-10
    gold_coins_earned: Mapped[int] = mapped_column(Integer, default=0)
    hp_damage_taken: Mapped[bool] = mapped_column(Boolean, default=False)

    main_quest: Mapped["MainQuest"] = relationship(back_populates="daily_quests")
    tasks: Mapped[list["Task"]] = relationship(
        back_populates="daily_quest", order_by="Task.position", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def quest_date(self) -> date:
        return rules.quest_date(self.main_quest.start_date, self.day_number)
