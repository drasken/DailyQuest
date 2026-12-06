import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.models.status import MainQuestStatus, sql_in
from app.timeutil import utcnow

if TYPE_CHECKING:  # relationship targets, imported for type checkers only (no import cycle)
    from app.models.character import Character
    from app.models.daily_quest import DailyQuest
    from app.models.sub_quest_result import SubQuestResult


class MainQuest(Base):
    """A 28-day / 4 Sub-Quest run (an "adventure"). At most one active per
    Character — enforced by a partial unique index, not just by route checks,
    so concurrent requests can't create two."""

    __tablename__ = "main_quests"
    __table_args__ = (
        Index(
            "uq_main_quests_one_active_per_character",
            "character_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
        ),
        CheckConstraint(f"status IN ({sql_in(MainQuestStatus)})", name="status_valid"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    character_id: Mapped[str] = mapped_column(ForeignKey("characters.id", ondelete="CASCADE"), index=True)
    objective: Mapped[str] = mapped_column(String)
    major_award: Mapped[str] = mapped_column(String)
    minor_award: Mapped[str] = mapped_column(String)
    start_date: Mapped[date] = mapped_column(Date)
    # start_date alone is too coarse to order by (several quests can start on
    # the same day); created_at is the ordering key for "most recent first".
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String, default=MainQuestStatus.ACTIVE)

    character: Mapped["Character"] = relationship(back_populates="main_quests")
    daily_quests: Mapped[list["DailyQuest"]] = relationship(
        back_populates="main_quest",
        order_by="DailyQuest.day_number",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    sub_quest_results: Mapped[list["SubQuestResult"]] = relationship(
        back_populates="main_quest",
        order_by="SubQuestResult.week_number",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
