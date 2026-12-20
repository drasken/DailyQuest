"""End-to-end game flow through HTTP. Audit findings C1-C4 and the rules spec."""

import pytest
from conftest import play_day, quest_ids, start_quest, text_of

from app.db import SessionLocal
from app.models.character import Character
from app.models.daily_quest import DailyQuest
from app.models.main_quest import MainQuest


def _state(user_id_cookie_client):
    """(character, main_quest) of the client's user, via the quest page owner."""
    from app.models.session import Session
    from app.security import hash_session_token

    token = user_id_cookie_client.cookies.get("dq_session")
    with SessionLocal() as db:
        user_id = db.get(Session, hash_session_token(token)).user_id
        character = db.query(Character).filter(Character.user_id == user_id).one()
        main_quest = (
            db.query(MainQuest)
            .filter(MainQuest.character_id == character.id)
            .order_by(MainQuest.created_at.desc())
            .first()
        )
        db.expunge_all()
        return character, main_quest


def test_perfect_adventure(player, clock):
    start_quest(player)
    for _ in range(28):
        r = play_day(player, clock, completed=10)
        assert r.status_code == 200
    assert "Major Award: Wyvern" in text_of(r.text)
    character, main_quest = _state(player)
    assert main_quest.status == "completed" and character.level == 2
    assert "Start New Main Quest" in player.get("/").text


def test_character_carries_over_to_next_adventure(player, clock):
    start_quest(player)
    for _ in range(28):
        play_day(player, clock)
    form = player.get("/quest/new").text
    assert 'value="Dunyar"' in form
    start_quest(player, objective="Second adventure")
    character, main_quest = _state(player)
    assert character.level == 2 and character.hp == 0 and main_quest.objective == "Second adventure"


def test_a_page_cannot_be_closed_before_its_date(player, clock):
    """C2: pacing rule."""
    start_quest(player)
    play_day(player, clock, completed=10)
    clock.advance(-1)  # still the same day
    page = player.get("/quest").text
    assert "you can close it from Friday 2 January" in page and "close-day-button" not in page

    dq_id, _ = quest_ids(player)
    assert dq_id is None  # no close form rendered
    _, main_quest = _state(player)
    with SessionLocal() as db:
        open_day = db.query(DailyQuest).filter_by(main_quest_id=main_quest.id, status="open").one()
    r = player.post(f"/daily-quests/{open_day.id}/close")
    assert "This page is for Friday 2 January" in r.text
    with SessionLocal() as db:
        assert db.get(DailyQuest, open_day.id).status == "open"

    clock.advance()
    assert "Close Day" in player.get("/quest").text


def test_closing_a_closed_day_is_refused(player, clock):
    """C3: the second request of a double-submit must not apply results twice."""
    start_quest(player)
    dq_id, _ = quest_ids(player)
    assert player.post(f"/daily-quests/{dq_id}/close").status_code == 200
    clock.advance()
    assert player.post(f"/daily-quests/{dq_id}/close").status_code == 409
    _, main_quest = _state(player)
    with SessionLocal() as db:
        assert db.query(DailyQuest).filter_by(main_quest_id=main_quest.id).count() == 2


def test_failed_day_wounds_and_repeats_mission(player, clock):
    start_quest(player)
    dq_id, _ = quest_ids(player)
    player.patch(f"/daily-quests/{dq_id}", data={"mission_text": "Storm the gate"})
    r = play_day(player, clock, completed=7)
    assert "Took 1 wound" in r.text
    assert "Storm the gate" in player.get("/quest").text
    play_day(player, clock, completed=8)
    assert "Storm the gate" not in player.get("/quest").text


def test_three_wounds_kill_the_pc(player, clock):
    start_quest(player)
    for _ in range(3):
        r = play_day(player, clock, completed=0)
    assert "Dunyar has fallen" in r.text
    _, main_quest = _state(player)
    assert main_quest.status == "failed"
    with SessionLocal() as db:
        assert db.query(DailyQuest).filter_by(main_quest_id=main_quest.id).count() == 3


def test_heal_on_streak_early_in_the_week(player, clock):
    """C1: days 2-4 perfect heal the wound at the week's close (old code only looked at days 5-7)."""
    start_quest(player)
    play_day(player, clock, completed=0)  # wound
    for _ in range(3):
        play_day(player, clock, completed=10)
    for _ in range(2):
        play_day(player, clock, completed=8)
    r = play_day(player, clock, completed=8)  # day 7
    assert "1 wound healed" in r.text
    character, _ = _state(player)
    assert character.hp == 0


def test_no_heal_without_consecutive_perfect_days(player, clock):
    start_quest(player)
    for completed in (0, 10, 10, 9, 10, 10, 9):
        r = play_day(player, clock, completed=completed)
    assert "healed" not in r.text
    character, _ = _state(player)
    assert character.hp == 1


def test_weekly_platinum(player, clock):
    start_quest(player)
    for completed in (10, 10, 10, 9, 9, 8, 8):  # 3+3+3+2+2+1+1 = 15 Gold
        r = play_day(player, clock, completed=completed)
    assert "+2 Platinum Coins" in r.text
    assert "2 Platinum Coins" in player.get("/quest").text


def test_only_one_active_quest(player, clock):
    start_quest(player)
    r = player.post(
        "/quest/new",
        data={"character_name": "X", "objective": "o", "major_award": "M", "minor_award": "m"},
    )
    assert r.status_code == 409


def test_log_shows_history(player, clock):
    start_quest(player)
    play_day(player, clock, completed=9)
    log = text_of(player.get("/log").text)
    assert "Save Minas Pang" in log and "Day 1 (2026-01-01)" in log and "9 of 10 tasks, 2 Gold Coins" in log


def test_saving_a_task_answers_saved_without_sending_the_row(player, clock):
    """BUG1: the server used to send the row back and the page swapped it in,
    which dropped a tick queued behind a text save. Now it only says "saved"
    (204, empty) and the page keeps its own row."""
    start_quest(player)
    _, tasks = quest_ids(player)
    r = player.patch(f"/tasks/{tasks[0]}", data={"text": "Feed the wyvern", "completed": "on"})
    assert r.status_code == 204 and r.content == b""
    page = player.get("/quest").text
    assert 'value="Feed the wyvern"' in page and page.count("checked") == 1
    assert 'hx-swap="outerHTML"' not in page and 'hx-target="closest .task-row"' not in page


def test_text_saves_while_typing_and_ticks_at_once(player, clock):
    """BUG2: text fields save ~1 s after typing stops (and on leaving the
    field); checkboxes save on every change."""
    start_quest(player)
    page = player.get("/quest").text
    debounced = 'hx-trigger="input changed delay:800ms, change"'
    assert page.count(debounced) == 11  # the mission + 10 task texts
    assert page.count('hx-trigger="change"') == 10  # the 10 checkboxes


def test_save_sent_while_leaving_the_page_is_accepted(player, clock):
    """app.js re-sends unconfirmed fields with fetch(keepalive) when the page is
    left: a plain same-origin PATCH, without htmx's headers."""
    start_quest(player)
    dq_id, tasks = quest_ids(player)
    same_origin = {"Sec-Fetch-Site": "same-origin"}
    r = player.patch(f"/tasks/{tasks[1]}", data={"text": "Last words", "completed": "on"}, headers=same_origin)
    assert r.status_code == 204
    r = player.patch(f"/daily-quests/{dq_id}", data={"mission_text": "Cross the bridge"}, headers=same_origin)
    assert r.status_code == 204
    page = player.get("/quest").text
    assert 'value="Last words"' in page and ">Cross the bridge</textarea>" in page


def test_saves_on_a_day_closed_elsewhere_answer_409(player, clock):
    """app.js shows "already closed, maybe on another device" for a 409 and
    stops retrying, so both kinds of save must answer exactly that."""
    start_quest(player)
    dq_id, tasks = quest_ids(player)
    hx = {"HX-Request": "true"}
    assert player.post(f"/daily-quests/{dq_id}/close").status_code == 200  # e.g. on the phone
    assert player.patch(f"/tasks/{tasks[0]}", data={"completed": "on"}, headers=hx).status_code == 409
    assert player.patch(f"/daily-quests/{dq_id}", data={"mission_text": "late"}, headers=hx).status_code == 409


def test_save_error_notice_is_announced(player, clock):
    start_quest(player)
    page = player.get("/quest").text
    assert '<p id="autosave-error" class="error" role="status" hidden>' in page


# --- New-quest form (BUG6) -----------------------------------------------------

QUEST_FORM = {"character_name": "Dunyar", "objective": "o", "major_award": "Wyvern", "minor_award": "Wolf"}


def test_line_breaks_count_as_the_browser_counts_them(player, clock):
    """A form sends each line break as two characters (CR LF): 999 characters
    with 9 line breaks passed the browser's 1000 limit but were refused."""
    objective = ("x" * 99 + "\r\n") * 9 + "x" * 99  # 999 as typed, 1008 as sent
    r = player.post("/quest/new", data={**QUEST_FORM, "objective": objective}, follow_redirects=False)
    assert r.status_code == 303
    _, main_quest = _state(player)
    assert main_quest.objective == objective.replace("\r\n", "\n") and len(main_quest.objective) == 999


def test_too_long_text_is_refused_with_the_form_kept(player, clock):
    r = player.post("/quest/new", data={**QUEST_FORM, "objective": "x" * 1001, "character_description": "Brave"})
    assert r.status_code == 400 and "The objective is too long: at most 1000 characters." in r.text
    assert 'value="Dunyar"' in r.text and ">Brave</textarea>" in r.text and 'value="Wyvern"' in r.text


@pytest.mark.parametrize("field", ["character_name", "objective", "major_award", "minor_award"])
def test_spaces_only_are_refused(player, clock, field):
    r = player.post("/quest/new", data={**QUEST_FORM, field: "  \r\n "}, follow_redirects=False)
    assert r.status_code == 400 and "can&#39;t be empty" in r.text
    with SessionLocal() as db:
        assert db.query(MainQuest).count() == 0


def test_text_is_trimmed(player, clock):
    player.post("/quest/new", data={**QUEST_FORM, "character_name": "  Dunyar \r\n"})
    character, _ = _state(player)
    assert character.name == "Dunyar"


def test_typed_text_is_escaped_when_the_form_comes_back(player, clock):
    r = player.post("/quest/new", data={**QUEST_FORM, "character_name": "<script>x</script>", "objective": " "})
    assert r.status_code == 400
    assert "<script>x</script>" not in r.text and "&lt;script&gt;x&lt;/script&gt;" in r.text


def test_second_active_quest_keeps_the_form(player, clock):
    start_quest(player)
    r = player.post("/quest/new", data={**QUEST_FORM, "objective": "Another tower"})
    assert r.status_code == 409 and "already exists" in r.text and ">Another tower</textarea>" in r.text
