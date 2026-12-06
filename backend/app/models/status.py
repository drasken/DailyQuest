"""Status values. StrEnum members are real strings, so they compare equal to
the plain strings stored in the DB and render as their value in templates
and JSON. The DB enforces the same sets with CHECK constraints."""

from enum import StrEnum


class MainQuestStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"


class DailyQuestStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


def sql_in(enum: type[StrEnum]) -> str:
    """'a', 'b', 'c' for a CHECK (... IN (...)) constraint."""
    return ", ".join(f"'{member.value}'" for member in enum)
