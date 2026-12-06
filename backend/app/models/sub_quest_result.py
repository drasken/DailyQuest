import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:  # relationship targets, imported for type checkers only (no import cycle)
    from app.models.main_quest import MainQuest


class SubQuestResult(Base):
    """Outcome of a closed 7-day Sub-Quest (week), kept for history display
    and for summing Platinum Coins at the end of the Main Quest."""

    __tablename__ = "sub_quest_results"
    __table_args__ = (
        UniqueConstraint("main_quest_id", "week_number"),
        CheckConstraint("week_number BETWEEN 1 AND 4", name="week_number_range"),
        CheckConstraint("platinum_coins_earned BETWEEN 0 AND 3", name="platinum_range"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    main_quest_id: Mapped[str] = mapped_column(ForeignKey("main_quests.id", ondelete="CASCADE"), index=True)
    week_number: Mapped[int] = mapped_column(Integer)  # 1-4
    gold_coins_sum: Mapped[int] = mapped_column(Integer)
    platinum_coins_earned: Mapped[int] = mapped_column(Integer)
    hp_healed: Mapped[bool] = mapped_column(Boolean, default=False)

    main_quest: Mapped["MainQuest"] = relationship(back_populates="sub_quest_results")
