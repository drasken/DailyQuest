import pytest

from app.core import rules

# --- Chapter 3: Daily Quest close-out ---


def test_pdf_worked_example_day_15_dunyar():
    """Original PDF, Chapter 3 example: Dunyar completes 9/10 tasks on Day #15
    and earns 2 Golden Tokens (2 Gold Coins in our terminology)."""
    result = rules.close_daily_quest(9)
    assert result.gold_coins_earned == 2
    assert result.hp_damage_taken is False


@pytest.mark.parametrize(
    "tasks_completed, expected_gold, expected_damage",
    [
        (10, 3, False),
        (9, 2, False),
        (8, 1, False),
        (7, 0, True),
        (0, 0, True),
    ],
)
def test_close_daily_quest_thresholds(tasks_completed, expected_gold, expected_damage):
    result = rules.close_daily_quest(tasks_completed)
    assert result.gold_coins_earned == expected_gold
    assert result.hp_damage_taken == expected_damage


@pytest.mark.parametrize("invalid", [-1, 11])
def test_close_daily_quest_rejects_out_of_range(invalid):
    with pytest.raises(ValueError):
        rules.close_daily_quest(invalid)


# --- Chapter 4: Sub-Quest (weekly) close-out ---


@pytest.mark.parametrize(
    "gold_sum, expected_platinum",
    [
        (20, 3),
        (19, 2),
        (15, 2),
        (14, 1),
        (8, 1),
        (7, 0),
        (0, 0),
    ],
)
def test_close_sub_quest_platinum_thresholds(gold_sum, expected_platinum):
    result = rules.close_sub_quest(gold_sum, week_tasks_completed=[])
    assert result.platinum_coins_earned == expected_platinum


@pytest.mark.parametrize(
    "week",
    [
        [10, 10, 10, 0, 0, 0, 0],  # streak at the start of the week
        [0, 0, 10, 10, 10, 0, 0],  # in the middle
        [0, 0, 0, 0, 10, 10, 10],  # at the end
        [10, 10, 10, 10, 10, 10, 10],
    ],
)
def test_close_sub_quest_heals_on_any_three_day_perfect_streak(week):
    assert rules.close_sub_quest(0, week_tasks_completed=week).hp_healed is True


@pytest.mark.parametrize(
    "week",
    [
        [10, 10, 9, 10, 10, 9, 10],
        [10, 0, 10, 0, 10, 0, 10],
        [10, 10],
        [],
    ],
)
def test_close_sub_quest_no_heal_without_three_consecutive_perfect_days(week):
    assert rules.close_sub_quest(0, week_tasks_completed=week).hp_healed is False


# --- Chapter 3, rule 6: death ---


@pytest.mark.parametrize(
    "damage, expected_dead",
    [(0, False), (1, False), (2, False), (3, True), (4, True)],
)
def test_is_dead(damage, expected_dead):
    assert rules.is_dead(damage) is expected_dead


# --- Chapter 5: end of Main Quest ---


@pytest.mark.parametrize(
    "platinum, expected_success, expected_leveled_up, expected_award",
    [
        (11, True, True, "major"),
        (9, True, True, "minor"),
        (10, True, True, "minor"),
        (5, True, True, None),
        (8, True, True, None),
        (4, False, False, None),
        (0, False, False, None),
    ],
)
def test_close_main_quest_thresholds(platinum, expected_success, expected_leveled_up, expected_award):
    result = rules.close_main_quest(platinum)
    assert result.success == expected_success
    assert result.leveled_up == expected_leveled_up
    assert result.award == expected_award


# --- boundary helpers ---


@pytest.mark.parametrize(
    "day_number, expected",
    [(7, True), (14, True), (21, True), (28, True), (1, False), (6, False), (8, False)],
)
def test_is_sub_quest_boundary(day_number, expected):
    assert rules.is_sub_quest_boundary(day_number) == expected


@pytest.mark.parametrize("day_number, expected", [(28, True), (27, False), (7, False)])
def test_is_main_quest_end(day_number, expected):
    assert rules.is_main_quest_end(day_number) == expected


@pytest.mark.parametrize(
    "day, week, start",
    [(1, 1, 1), (7, 1, 1), (8, 2, 8), (14, 2, 8), (15, 3, 15), (28, 4, 22)],
)
def test_week_helpers(day, week, start):
    assert rules.week_number_for(day) == week
    assert rules.week_start_day(day) == start
