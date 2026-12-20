from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import rules
from app.db import get_db
from app.models.character import Character
from app.models.daily_quest import DailyQuest
from app.models.main_quest import MainQuest
from app.models.status import DailyQuestStatus, MainQuestStatus
from app.models.sub_quest_result import SubQuestResult
from app.models.task import Task
from app.models.user import User
from app.routes.deps import get_current_user
from app.routes.main_quest import closed_week_days, create_daily_quest, page_timing, platinum_total
from app.templates_config import templates
from app.timeutil import local_today

router = APIRouter()


def _owned_task(db: Session, task_id: str, user: User) -> Task:
    task = (
        db.query(Task)
        .join(DailyQuest, Task.daily_quest_id == DailyQuest.id)
        .join(MainQuest, DailyQuest.main_quest_id == MainQuest.id)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Task.id == task_id, Character.user_id == user.id)
        .first()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _owned_open_daily_quest(db: Session, daily_quest_id: str, user: User) -> DailyQuest:
    daily_quest = (
        db.query(DailyQuest)
        .join(MainQuest, DailyQuest.main_quest_id == MainQuest.id)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(DailyQuest.id == daily_quest_id, Character.user_id == user.id)
        .first()
    )
    if daily_quest is None:
        raise HTTPException(status_code=404, detail="Daily Quest not found")
    if daily_quest.status != DailyQuestStatus.OPEN:
        raise HTTPException(status_code=409, detail="Daily Quest is already closed")
    return daily_quest


@router.patch("/tasks/{task_id}")
def update_task(
    task_id: str,
    text: str | None = Form(None, max_length=255),
    completed: str | None = Form(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = _owned_task(db, task_id, user)
    if task.daily_quest.status != DailyQuestStatus.OPEN:
        raise HTTPException(status_code=409, detail="Daily Quest is already closed")
    if text is not None:
        task.text = text
    # HTML checkboxes only send a value when checked; absence means unchecked.
    task.completed = completed is not None
    db.commit()
    # Nothing to swap: the row already shows what was saved. Sending the row
    # back and replacing it dropped a tick queued meanwhile (report BUG1).
    return Response(status_code=204)


@router.patch("/daily-quests/{daily_quest_id}")
def update_mission(
    daily_quest_id: str,
    mission_text: str = Form("", max_length=2000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    daily_quest = _owned_open_daily_quest(db, daily_quest_id, user)
    daily_quest.mission_text = mission_text
    db.commit()
    return Response(status_code=204)  # nothing to swap: the textarea already shows it


@router.post("/daily-quests/{daily_quest_id}/close")
def close_daily_quest(
    request: Request,
    daily_quest_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The daily procedure (PDF ch.3), then the weekly (ch.4) and final (ch.5)
    procedures when the day is a boundary. See ARCHITECTURE.org."""
    daily_quest = _owned_open_daily_quest(db, daily_quest_id, user)
    main_quest = daily_quest.main_quest
    character = main_quest.character
    today = local_today(request)

    if page_timing(daily_quest, today) == "future":
        # Pacing rule: a page can be closed on its own date or later, never before.
        return templates.TemplateResponse(
            request, "partials/close_result.html", {"too_early": True, "daily_quest": daily_quest}
        )

    tasks_completed = sum(1 for t in daily_quest.tasks if t.completed)
    daily_result = rules.close_daily_quest(tasks_completed)

    # Atomic open→closed transition: if two requests race to close the same
    # day, exactly one UPDATE matches; the other gets 409 instead of
    # applying the day's results twice.
    claimed = db.execute(
        update(DailyQuest)
        .where(DailyQuest.id == daily_quest.id, DailyQuest.status == DailyQuestStatus.OPEN)
        .values(
            status=DailyQuestStatus.CLOSED,
            closed_on=today,
            tasks_completed=tasks_completed,
            gold_coins_earned=daily_result.gold_coins_earned,
            hp_damage_taken=daily_result.hp_damage_taken,
        )
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Daily Quest is already closed")
    db.expire(daily_quest)

    if daily_result.hp_damage_taken:
        character.hp += 1
    dead = rules.is_dead(character.hp)

    sub_quest_result = None
    main_quest_result = None
    next_day = None

    if dead:
        # Ch.3 rule 6: 3 wounds end the Main Quest immediately — no weekly or
        # final procedure runs for this day.
        main_quest.status = MainQuestStatus.FAILED
    else:
        if rules.is_sub_quest_boundary(daily_quest.day_number):
            week_days = closed_week_days(db, main_quest.id, daily_quest.day_number)
            gold_sum = sum(d.gold_coins_earned for d in week_days)
            sub_result = rules.close_sub_quest(gold_sum, [d.tasks_completed for d in week_days])
            if sub_result.hp_healed:
                character.hp = max(0, character.hp - 1)
            sub_quest_result = SubQuestResult(
                main_quest_id=main_quest.id,
                week_number=rules.week_number_for(daily_quest.day_number),
                gold_coins_sum=gold_sum,
                platinum_coins_earned=sub_result.platinum_coins_earned,
                hp_healed=sub_result.hp_healed,
            )
            db.add(sub_quest_result)
            db.flush()

        if rules.is_main_quest_end(daily_quest.day_number):
            main_quest_result = rules.close_main_quest(platinum_total(db, main_quest.id))
            main_quest.status = MainQuestStatus.COMPLETED if main_quest_result.success else MainQuestStatus.FAILED
            if main_quest_result.leveled_up:
                character.level += 1
        else:
            # Ch.3 rules 7-9: a failed day repeats its mission; tasks carry over
            # as a starting point for tomorrow's list.
            next_day = create_daily_quest(
                db,
                main_quest.id,
                day_number=daily_quest.day_number + 1,
                opened_on=today,
                mission_text=daily_quest.mission_text if daily_result.hp_damage_taken else "",
                task_texts=[t.text for t in daily_quest.tasks],
            )

    try:
        db.commit()
    except IntegrityError:  # backstop: unique (main_quest_id, day_number) / (main_quest_id, week_number)
        db.rollback()
        raise HTTPException(status_code=409, detail="Daily Quest is already closed") from None

    return templates.TemplateResponse(
        request,
        "partials/close_result.html",
        {
            "daily_result": daily_result,
            "character": character,
            "main_quest": main_quest,
            "is_dead": dead,
            "sub_quest_result": sub_quest_result,
            "main_quest_result": main_quest_result,
            "quest_ended": dead or (main_quest_result is not None),
            "next_day": next_day,
            "next_timing": page_timing(next_day, today) if next_day else None,
        },
    )
