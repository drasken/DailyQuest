"""End-to-end game flow through HTTP. Audit findings C1-C4 and the rules spec."""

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


def test_perfect_adventure(guest, clock):
    start_quest(guest)
    for _ in range(28):
        r = play_day(guest, clock, completed=10)
        assert r.status_code == 200
    assert "Major Award: Wyvern" in text_of(r.text)
    character, main_quest = _state(guest)
    assert main_quest.status == "completed" and character.level == 2
    assert "Start New Main Quest" in guest.get("/").text


def test_character_carries_over_to_next_adventure(guest, clock):
    start_quest(guest)
    for _ in range(28):
        play_day(guest, clock)
    form = guest.get("/quest/new").text
    assert 'value="Dunyar"' in form
    start_quest(guest, objective="Second adventure")
    character, main_quest = _state(guest)
    assert character.level == 2 and character.hp == 0 and main_quest.objective == "Second adventure"


def test_a_page_cannot_be_closed_before_its_date(guest, clock):
    """C2: pacing rule."""
    start_quest(guest)
    play_day(guest, clock, completed=10)
    clock.advance(-1)  # still the same day
    page = guest.get("/quest").text
    assert "you can close it from Friday 2 January" in page and "close-day-button" not in page

    dq_id, _ = quest_ids(guest)
    assert dq_id is None  # no close form rendered
    _, main_quest = _state(guest)
    with SessionLocal() as db:
        open_day = db.query(DailyQuest).filter_by(main_quest_id=main_quest.id, status="open").one()
    r = guest.post(f"/daily-quests/{open_day.id}/close")
    assert "This page is for Friday 2 January" in r.text
    with SessionLocal() as db:
        assert db.get(DailyQuest, open_day.id).status == "open"

    clock.advance()
    assert "Close Day" in guest.get("/quest").text


def test_closing_a_closed_day_is_refused(guest, clock):
    """C3: the second request of a double-submit must not apply results twice."""
    start_quest(guest)
    dq_id, _ = quest_ids(guest)
    assert guest.post(f"/daily-quests/{dq_id}/close").status_code == 200
    clock.advance()
    assert guest.post(f"/daily-quests/{dq_id}/close").status_code == 409
    _, main_quest = _state(guest)
    with SessionLocal() as db:
        assert db.query(DailyQuest).filter_by(main_quest_id=main_quest.id).count() == 2


def test_failed_day_wounds_and_repeats_mission(guest, clock):
    start_quest(guest)
    dq_id, _ = quest_ids(guest)
    guest.patch(f"/daily-quests/{dq_id}", data={"mission_text": "Storm the gate"})
    r = play_day(guest, clock, completed=7)
    assert "Took 1 wound" in r.text
    assert "Storm the gate" in guest.get("/quest").text
    play_day(guest, clock, completed=8)
    assert "Storm the gate" not in guest.get("/quest").text


def test_three_wounds_kill_the_pc(guest, clock):
    start_quest(guest)
    for _ in range(3):
        r = play_day(guest, clock, completed=0)
    assert "Dunyar has fallen" in r.text
    _, main_quest = _state(guest)
    assert main_quest.status == "failed"
    with SessionLocal() as db:
        assert db.query(DailyQuest).filter_by(main_quest_id=main_quest.id).count() == 3


def test_heal_on_streak_early_in_the_week(guest, clock):
    """C1: days 2-4 perfect heal the wound at the week's close (old code only looked at days 5-7)."""
    start_quest(guest)
    play_day(guest, clock, completed=0)  # wound
    for _ in range(3):
        play_day(guest, clock, completed=10)
    for _ in range(2):
        play_day(guest, clock, completed=8)
    r = play_day(guest, clock, completed=8)  # day 7
    assert "1 wound healed" in r.text
    character, _ = _state(guest)
    assert character.hp == 0


def test_no_heal_without_consecutive_perfect_days(guest, clock):
    start_quest(guest)
    for completed in (0, 10, 10, 9, 10, 10, 9):
        r = play_day(guest, clock, completed=completed)
    assert "healed" not in r.text
    character, _ = _state(guest)
    assert character.hp == 1


def test_weekly_platinum(guest, clock):
    start_quest(guest)
    for completed in (10, 10, 10, 9, 9, 8, 8):  # 3+3+3+2+2+1+1 = 15 Gold
        r = play_day(guest, clock, completed=completed)
    assert "+2 Platinum Coins" in r.text
    assert "2 Platinum Coins" in guest.get("/quest").text


def test_only_one_active_quest(guest, clock):
    start_quest(guest)
    r = guest.post(
        "/quest/new",
        data={"character_name": "X", "objective": "o", "major_award": "M", "minor_award": "m"},
    )
    assert r.status_code == 409


def test_log_shows_history(guest, clock):
    start_quest(guest)
    play_day(guest, clock, completed=9)
    log = text_of(guest.get("/log").text)
    assert "Save Minas Pang" in log and "Day 1 (2026-01-01)" in log and "9 of 10 tasks, 2 Gold Coins" in log


def test_saving_a_task_answers_saved_without_sending_the_row(guest, clock):
    """BUG1: the server used to send the row back and the page swapped it in,
    which dropped a tick queued behind a text save. Now it only says "saved"
    (204, empty) and the page keeps its own row."""
    start_quest(guest)
    _, tasks = quest_ids(guest)
    r = guest.patch(f"/tasks/{tasks[0]}", data={"text": "Feed the wyvern", "completed": "on"})
    assert r.status_code == 204 and r.content == b""
    page = guest.get("/quest").text
    assert 'value="Feed the wyvern"' in page and page.count("checked") == 1
    assert 'hx-swap="outerHTML"' not in page and 'hx-target="closest .task-row"' not in page


def test_text_saves_while_typing_and_ticks_at_once(guest, clock):
    """BUG2: text fields save ~1 s after typing stops (and on leaving the
    field); checkboxes save on every change."""
    start_quest(guest)
    page = guest.get("/quest").text
    debounced = 'hx-trigger="input changed delay:800ms, change"'
    assert page.count(debounced) == 11  # the mission + 10 task texts
    assert page.count('hx-trigger="change"') == 10  # the 10 checkboxes


def test_save_sent_while_leaving_the_page_is_accepted(guest, clock):
    """app.js re-sends unconfirmed fields with fetch(keepalive) when the page is
    left: a plain same-origin PATCH, without htmx's headers."""
    start_quest(guest)
    dq_id, tasks = quest_ids(guest)
    same_origin = {"Sec-Fetch-Site": "same-origin"}
    r = guest.patch(f"/tasks/{tasks[1]}", data={"text": "Last words", "completed": "on"}, headers=same_origin)
    assert r.status_code == 204
    r = guest.patch(f"/daily-quests/{dq_id}", data={"mission_text": "Cross the bridge"}, headers=same_origin)
    assert r.status_code == 204
    page = guest.get("/quest").text
    assert 'value="Last words"' in page and ">Cross the bridge</textarea>" in page


def test_saves_on_a_day_closed_elsewhere_answer_409(guest, clock):
    """app.js shows "already closed, maybe on another device" for a 409 and
    stops retrying, so both kinds of save must answer exactly that."""
    start_quest(guest)
    dq_id, tasks = quest_ids(guest)
    hx = {"HX-Request": "true"}
    assert guest.post(f"/daily-quests/{dq_id}/close").status_code == 200  # e.g. on the phone
    assert guest.patch(f"/tasks/{tasks[0]}", data={"completed": "on"}, headers=hx).status_code == 409
    assert guest.patch(f"/daily-quests/{dq_id}", data={"mission_text": "late"}, headers=hx).status_code == 409


def test_save_error_notice_is_announced(guest, clock):
    start_quest(guest)
    page = guest.get("/quest").text
    assert '<p id="autosave-error" class="error" role="status" hidden>' in page
