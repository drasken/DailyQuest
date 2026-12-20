"""The pixel-lite UI: pluralised copy, the Gold tally, hearts, result screens."""

import re
from pathlib import Path

from conftest import play_day, quest_ids, start_quest, text_of

from app.templates_config import STATIC_DIR, plural, templates

TALLY_TEMPLATE = Path(templates.env.loader.searchpath[0]) / "partials" / "tally_text.html"


def test_plural():
    assert plural(1, "Gold Coin") == "1 Gold Coin"
    assert plural(0, "Gold Coin") == "0 Gold Coins"
    assert plural(3, "heart") == "3 hearts"


def _tally(page: str) -> str:
    return text_of(re.search(r"data-tally-text[^>]*>(.*?)</p>", page, re.S).group(1))


def test_tally_follows_ticked_tasks(player, clock):
    start_quest(player)
    page = player.get("/quest").text
    assert _tally(page) == "0 of 10: 8 more to earn Gold. Fewer than 8 costs a heart."
    assert page.count("tally-slot is-goal") == 3  # slots 8, 9 and 10 earn Gold

    _, tasks = quest_ids(player)
    for task_id in tasks[:9]:
        player.patch(f"/tasks/{task_id}", data={"completed": "on", "text": "t"})
    page = player.get("/quest").text
    assert _tally(page) == "9 of 10: 2 Gold Coins so far, one more for 3."
    assert page.count("is-done") == 9


def test_tally_wording_matches_app_js():
    """app.js re-renders the same sentences client-side; they must not drift."""
    js = (STATIC_DIR / "app.js").read_text()
    for sentence in (
        "All 10 done: 3 Gold Coins when you close the day!",
        "9 of 10: 2 Gold Coins so far, one more for 3.",
        "8 of 10: 1 Gold Coin so far, one more for 2.",
        " more to earn Gold. Fewer than 8 costs a heart.",
    ):
        assert sentence in TALLY_TEMPLATE.read_text()
        assert sentence in js


def test_hearts_show_wounds(player, clock):
    start_quest(player)
    r = play_day(player, clock, completed=3)
    assert "Took 1 wound" in r.text and "2 hearts left" in r.text
    page = player.get("/quest").text
    assert page.count("px-heart is-empty") == 1
    assert "2 hearts left of 3" in page


def test_gold_result_shows_one_coin_per_coin(player, clock):
    start_quest(player)
    r = play_day(player, clock, completed=10)
    assert "+3 Gold Coins" in r.text and "A perfect day." in r.text
    assert r.text.count("px-icon px-coin") == 3
