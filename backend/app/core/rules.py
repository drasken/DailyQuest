"""Pure rules engine for the Daily Quest game.

Every function here is pure: plain values in, plain values out, no I/O
and no database access. The API layer is responsible for persisting
results and for deciding *when* to call these (always in response to a
user action closing a Daily Quest — never on a scheduler).

"""

from dataclasses import dataclass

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


def close_sub_quest(
    gold_coins_sum: int, last_three_tasks_completed: list[int]
) -> SubQuestCloseResult:
    """Chapter 4: score a finished 7-day Sub-Quest.

    `last_three_tasks_completed` is the tasks-completed count of the 3 most
    recently closed Daily Quests, oldest first. Healing triggers on 3
    consecutive perfect (10/10) days, independent of Sub-Quest boundaries.
    """
    if gold_coins_sum >= 20:
        platinum_coins_earned = 3
    elif gold_coins_sum >= 15:
        platinum_coins_earned = 2
    elif gold_coins_sum >= 8:
        platinum_coins_earned = 1
    else:
        platinum_coins_earned = 0

    hp_healed = len(last_three_tasks_completed) == 3 and all(
        count == TASKS_PER_DAILY_QUEST for count in last_three_tasks_completed
    )

    return SubQuestCloseResult(platinum_coins_earned=platinum_coins_earned, hp_healed=hp_healed)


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


def is_sub_quest_boundary(day_number: int) -> bool:
    """True on the day a Sub-Quest (week) closes, i.e. day 7, 14, 21, 28."""
    return day_number % DAILY_QUESTS_PER_SUB_QUEST == 0


def is_main_quest_end(day_number: int) -> bool:
    """True on the day the whole Main Quest closes, i.e. day 28."""
    return day_number == DAILY_QUESTS_PER_MAIN_QUEST
