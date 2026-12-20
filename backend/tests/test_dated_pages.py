"""Every page belongs to one calendar date: start date + day number - 1.
BUG9: a page closed late used to take the place of the next day's."""

import re
from datetime import date

import pytest
from conftest import play_day, quest_ids, start_quest, text_of

from app.core import rules

FRIDAY, SATURDAY, SUNDAY = date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 20)


def close_page(client, clock, completed=10):
    """play_day without moving the clock. True if the page was really closed."""
    r = play_day(client, clock, completed)
    clock.advance(-1)
    assert r.status_code == 200
    return "You can close it from that day on" not in r.text


def logged_dates(client):
    return re.findall(r"Day (\d+) \((\S+)\)", text_of(client.get("/log").text))


def test_quest_date():
    assert rules.quest_date(FRIDAY, 1) == FRIDAY
    assert rules.quest_date(FRIDAY, 28) == date(2027, 1, 14)


def test_closing_the_next_morning_does_not_use_up_the_new_day(player, clock):
    clock.today = FRIDAY
    start_quest(player)
    clock.today = SATURDAY
    page = text_of(player.get("/quest").text)
    assert "This page is for Friday 18 December" in page and "Close Friday 18 December" in page
    assert "Friday's mission" in page and "days to fill in" not in page

    r = play_day(player, clock)  # Friday's page, on Saturday morning
    clock.today = SATURDAY
    assert "Today's page is ready" in r.text
    assert "Today's mission" in player.get("/quest").text
    assert close_page(player, clock)  # Saturday's page, on Saturday evening
    assert not close_page(player, clock)  # Sunday's page has to wait for Sunday
    assert logged_dates(player) == [("2", "2026-12-19"), ("1", "2026-12-18")]


def test_missed_days_are_filled_in_oldest_first(player, clock):
    clock.today = FRIDAY
    start_quest(player)
    assert close_page(player, clock)
    clock.today = date(2026, 12, 22)  # Saturday, Sunday and Monday missed
    assert "You have 3 days to fill in" in player.get("/quest").text
    r = play_day(player, clock)
    clock.today = date(2026, 12, 22)
    assert "Next page to fill in: Sunday 20 December" in r.text
    for _ in range(3):
        assert close_page(player, clock)
    assert not close_page(player, clock)
    assert [day for _, day in logged_dates(player)] == [f"2026-12-{d}" for d in (22, 21, 20, 19, 18)]


def test_missed_days_cost_nothing_until_their_page_is_closed(player, clock):
    clock.today = FRIDAY
    start_quest(player)
    clock.today = date(2027, 3, 1)  # long after day 28
    page = text_of(player.get("/quest").text)
    assert "3 hearts left of 3" in page and "You have 28 days to fill in" in page
    for _ in range(28):
        assert close_page(player, clock)
    assert "No adventure in progress" in player.get("/quest").text


def test_a_new_adventure_uses_its_own_dates(player, clock):
    """After a death the new adventure starts the same day, even if the old
    one already used that date."""
    clock.today = FRIDAY
    start_quest(player)
    clock.today = SUNDAY
    for _ in range(3):
        assert close_page(player, clock, completed=0)
    start_quest(player, objective="Second try")
    assert "Sunday 20 December" in player.get("/quest").text
    assert close_page(player, clock)
    assert logged_dates(player)[0] == ("1", "2026-12-20")


def test_page_open_since_yesterday_closes_the_right_day(player, clock):
    """The button belongs to its page, whatever the time it's pressed."""
    clock.today = FRIDAY
    start_quest(player)
    dq_id, _ = quest_ids(player)
    clock.today = SATURDAY
    assert player.post(f"/daily-quests/{dq_id}/close").status_code == 200
    assert logged_dates(player) == [("1", "2026-12-18")]


@pytest.mark.parametrize(("today", "label"), [(FRIDAY, "Friday 18 December (today)"), (SATURDAY, "Friday 18 December")])
def test_the_date_is_in_the_page_header(player, clock, today, label):
    clock.today = FRIDAY
    start_quest(player)
    clock.today = today
    header = text_of(re.search(r'class="day-date">(.*?)</p>', player.get("/quest").text, re.S).group(1))
    assert header == label


def test_export_has_each_page_date(player, clock):
    clock.today = FRIDAY
    start_quest(player)
    clock.today = SATURDAY
    assert close_page(player, clock)
    days = player.get("/settings/export").json()["main_quests"][0]["days"]
    assert [(d["date"], d["closed_on"]) for d in days] == [("2026-12-18", "2026-12-19"), ("2026-12-19", None)]
