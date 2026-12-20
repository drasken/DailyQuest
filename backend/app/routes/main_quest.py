from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func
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
from app.templates_config import templates
from app.timeutil import local_today

router = APIRouter()


def active_main_quest_for(db: Session, user: User) -> MainQuest | None:
    return (
        db.query(MainQuest)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Character.user_id == user.id, MainQuest.status == MainQuestStatus.ACTIVE)
        .first()
    )


def closed_week_days(db: Session, main_quest_id: str, day_number: int) -> list[DailyQuest]:
    """Closed Daily Quests of the Sub-Quest containing `day_number`, in day order."""
    return (
        db.query(DailyQuest)
        .filter(
            DailyQuest.main_quest_id == main_quest_id,
            DailyQuest.day_number >= rules.week_start_day(day_number),
            DailyQuest.day_number <= day_number,
            DailyQuest.status == DailyQuestStatus.CLOSED,
        )
        .order_by(DailyQuest.day_number)
        .all()
    )


def platinum_total(db: Session, main_quest_id: str) -> int:
    return (
        db.query(func.coalesce(func.sum(SubQuestResult.platinum_coins_earned), 0))
        .filter(SubQuestResult.main_quest_id == main_quest_id)
        .scalar()
    )


def page_timing(daily_quest: DailyQuest, today: date) -> str:
    """Where a page's own date lies for the user: "past", "today" or "future".
    Only a future page can't be closed yet."""
    if daily_quest.quest_date < today:
        return "past"
    return "today" if daily_quest.quest_date == today else "future"


def create_daily_quest(
    db: Session, main_quest_id: str, day_number: int, opened_on: date, mission_text: str, task_texts: list[str]
) -> DailyQuest:
    daily_quest = DailyQuest(
        main_quest_id=main_quest_id,
        day_number=day_number,
        opened_on=opened_on,
        mission_text=mission_text,
        status=DailyQuestStatus.OPEN,
    )
    db.add(daily_quest)
    db.flush()
    for position in range(rules.TASKS_PER_DAILY_QUEST):
        text = task_texts[position] if position < len(task_texts) else ""
        db.add(Task(daily_quest_id=daily_quest.id, text=text, completed=False, position=position))
    db.flush()
    return daily_quest


@router.get("/quest/new")
def new_quest_form(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if active_main_quest_for(db, user) is not None:
        return RedirectResponse("/quest", status_code=303)
    character = db.query(Character).filter(Character.user_id == user.id).first()
    return templates.TemplateResponse(request, "quest_new.html", {"character": character})


@router.post("/quest/new")
def create_quest(
    request: Request,
    character_name: str = Form(..., min_length=1, max_length=100),
    character_description: str = Form("", max_length=1000),
    objective: str = Form(..., min_length=1, max_length=1000),
    major_award: str = Form(..., min_length=1, max_length=255),
    minor_award: str = Form(..., min_length=1, max_length=255),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    def conflict():
        return templates.TemplateResponse(
            request, "quest_new.html", {"error": "An active Main Quest already exists."}, status_code=409
        )

    if active_main_quest_for(db, user) is not None:
        return conflict()

    # One Character per user, reused across Main Quests so its level carries
    # over (PDF ch.5: "Update the PC data... Make a new adventure").
    character = db.query(Character).filter(Character.user_id == user.id).first()
    if character is None:
        character = Character(user_id=user.id, name=character_name)
        db.add(character)
    character.name = character_name
    character.description = character_description
    character.hp = 0  # wounds reset for a new adventure

    today = local_today(request)
    try:
        db.flush()
        main_quest = MainQuest(
            character_id=character.id,
            objective=objective,
            major_award=major_award,
            minor_award=minor_award,
            start_date=today,
            status=MainQuestStatus.ACTIVE,
        )
        db.add(main_quest)
        db.flush()
        create_daily_quest(db, main_quest.id, day_number=1, opened_on=today, mission_text="", task_texts=[])
        db.commit()
    except IntegrityError:  # a concurrent request created the Character/Main Quest first
        db.rollback()
        return conflict()

    return RedirectResponse("/quest", status_code=303)


def quest_day_context(request: Request, db: Session, main_quest: MainQuest) -> dict:
    """Everything partials/quest_day.html needs for the current open day."""
    daily_quest = (
        db.query(DailyQuest)
        .filter(DailyQuest.main_quest_id == main_quest.id, DailyQuest.status == DailyQuestStatus.OPEN)
        .first()
    )
    day_number = daily_quest.day_number if daily_quest else 1
    today = local_today(request)
    # Pages dated before today, this one included (none exist after day 28).
    pages_behind = 0
    if daily_quest:
        days_left = rules.DAILY_QUESTS_PER_MAIN_QUEST - day_number + 1
        pages_behind = max(0, min((today - daily_quest.quest_date).days, days_left))
    return {
        "main_quest": main_quest,
        "character": main_quest.character,
        "daily_quest": daily_quest,
        "week_number": rules.week_number_for(day_number),
        "week_gold_coins": sum(d.gold_coins_earned for d in closed_week_days(db, main_quest.id, day_number)),
        "platinum_coins": platinum_total(db, main_quest.id),
        "timing": page_timing(daily_quest, today) if daily_quest else None,
        "pages_behind": pages_behind,
    }


@router.get("/quest")
def quest_page(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    main_quest = active_main_quest_for(db, user)
    if main_quest is None:
        return templates.TemplateResponse(request, "quest.html", {"main_quest": None})
    return templates.TemplateResponse(request, "quest.html", quest_day_context(request, db, main_quest))
