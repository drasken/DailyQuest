from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutil import utcnow


class Invite(Base):
    """A personal, single-use invite code, made by the admin
    (`python -m app.admin invite NOTE`) and spent when someone creates an account.

    Only the code's SHA-256 is stored (`code_hash`), like session tokens: the
    code itself is printed once, when it's made. `used_by` is emptied if that
    account is deleted later; `used_at` keeps saying the code was spent.
    """

    __tablename__ = "invites"
    __table_args__ = (CheckConstraint("used_at IS NULL OR cancelled_at IS NULL", name="used_or_cancelled"),)

    # A small number, so the admin can type it: `cancel-invite 3`.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    note: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    @property
    def state(self) -> str:
        if self.cancelled_at is not None:
            return "cancelled"
        if self.used_at is not None:
            return "used"
        return "unused"
