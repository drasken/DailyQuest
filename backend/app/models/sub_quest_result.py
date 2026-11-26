import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class SubQuestResult(Base):
    """Outcome of a closed 7-day Sub-Quest (week), kept for history display
    and for summing Platinum Coins at the end of the Main Quest."""

    __tablename__ = "sub_quest_results"
    __table_args__ = (UniqueConstraint("main_quest_id", "week_number"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    main_quest_id: Mapped[str] = mapped_column(ForeignKey("main_quests.id", ondelete="CASCADE"), index=True)
    week_number: Mapped[int] = mapped_column(Integer)  # 1-4
    gold_coins_sum: Mapped[int] = mapped_column(Integer)
    platinum_coins_earned: Mapped[int] = mapped_column(Integer)
    hp_healed: Mapped[bool] = mapped_column(Boolean, default=False)

    main_quest: Mapped["MainQuest"] = relationship(back_populates="sub_quest_results")
