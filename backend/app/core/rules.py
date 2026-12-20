"""Pure rules engine for the Daily Quest game.

Every function here is pure: plain values in, plain values out, no I/O
and no database access. The API layer is responsible for persisting
results and for deciding *when* to call these (always in response to a
user action closing a Daily Quest — never on a scheduler).

"""

from dataclasses import dataclass
from datetime import date, timedelta

MAX_HP_DAMAGE = 3
TASKS_PER_DAILY_QUEST = 10
DAILY_QUESTS_PER_SUB_QUEST = 7
SUB_QUESTS_PER_MAIN_QUEST = 4
DAILY_QUESTS_PER_MAIN_QUEST = DAILY_QUESTS_PER_SUB_QUEST * SUB_QUESTS_PER_MAIN_QUEST


@dataclass(frozen=True)
class DailyCloseResult:
    gold_coins_earned: int
    hp_damage_taken: bool


def close_daily_quest(tasks_completed: int) -> DailyCloseResult:
    """Chapter 3: score a finished Daily Quest from its completed task count."""
    if not 0 <= tasks_completed <= TASKS_PER_DAILY_QUEST:
        raise ValueError(f"tasks_completed must be between 0 and {TASKS_PER_DAILY_QUEST}")

    if tasks_completed == 10:
        return DailyCloseResult(gold_coins_earned=3, hp_damage_taken=False)
    if tasks_completed == 9:
        return DailyCloseResult(gold_coins_earned=2, hp_damage_taken=False)
    if tasks_completed == 8:
        return DailyCloseResult(gold_coins_earned=1, hp_damage_taken=False)
    return DailyCloseResult(gold_coins_earned=0, hp_damage_taken=True)


@dataclass(frozen=True)
class SubQuestCloseResult:
    platinum_coins_earned: int
    hp_healed: bool


HEAL_STREAK_LENGTH = 3


def has_perfect_streak(tasks_completed_by_day: list[int], length: int = HEAL_STREAK_LENGTH) -> bool:
    """True if `length` consecutive entries are perfect (10/10) days."""
    streak = 0
    for count in tasks_completed_by_day:
        streak = streak + 1 if count == TASKS_PER_DAILY_QUEST else 0
        if streak >= length:
            return True
    return False


def close_sub_quest(gold_coins_sum: int, week_tasks_completed: list[int]) -> SubQuestCloseResult:
    """Chapter 4: score a finished 7-day Sub-Quest.

    `week_tasks_completed` is the tasks-completed count of each day of this
    week, in day order. Healing (rule 4) triggers if ANY 3 consecutive days
    within the week were perfect (10/10) — streaks don't span weeks.
    """
    if gold_coins_sum >= 20:
        platinum_coins_earned = 3
    elif gold_coins_sum >= 15:
        platinum_coins_earned = 2
    elif gold_coins_sum >= 8:
        platinum_coins_earned = 1
    else:
        platinum_coins_earned = 0

    return SubQuestCloseResult(
        platinum_coins_earned=platinum_coins_earned,
        hp_healed=has_perfect_streak(week_tasks_completed),
    )


def is_dead(total_hp_damage: int) -> bool:
    """Chapter 3, rule 6: 3 accumulated HP damage kills the PC."""
    return total_hp_damage >= MAX_HP_DAMAGE


@dataclass(frozen=True)
class MainQuestCloseResult:
    success: bool
    leveled_up: bool
    award: str | None  # "major", "minor", or None


def close_main_quest(total_platinum_coins: int) -> MainQuestCloseResult:
    """Chapter 5: score a finished 28-day Main Quest."""
    if total_platinum_coins >= 11:
        return MainQuestCloseResult(success=True, leveled_up=True, award="major")
    if total_platinum_coins >= 9:
        return MainQuestCloseResult(success=True, leveled_up=True, award="minor")
    if total_platinum_coins >= 5:
        return MainQuestCloseResult(success=True, leveled_up=True, award=None)
    return MainQuestCloseResult(success=False, leveled_up=False, award=None)


def quest_date(start_date: date, day_number: int) -> date:
    """The calendar date a page belongs to. A Main Quest covers 28 dates in a
    row from its start: day 1 is the start date, day 28 is 27 days later.
    Missed days don't move it; their pages are filled in later."""
    return start_date + timedelta(days=day_number - 1)


def is_sub_quest_boundary(day_number: int) -> bool:
    """True on the day a Sub-Quest (week) closes, i.e. day 7, 14, 21, 28."""
    return day_number % DAILY_QUESTS_PER_SUB_QUEST == 0


def is_main_quest_end(day_number: int) -> bool:
    """True on the day the whole Main Quest closes, i.e. day 28."""
    return day_number == DAILY_QUESTS_PER_MAIN_QUEST


def week_number_for(day_number: int) -> int:
    """Which Sub-Quest (1-4) a day (1-28) belongs to."""
    return (day_number - 1) // DAILY_QUESTS_PER_SUB_QUEST + 1


def week_start_day(day_number: int) -> int:
    """First day number of the Sub-Quest containing `day_number`."""
    return (week_number_for(day_number) - 1) * DAILY_QUESTS_PER_SUB_QUEST + 1
