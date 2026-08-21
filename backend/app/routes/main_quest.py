from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.character import Character
from app.models.daily_quest import DailyQuest
from app.models.main_quest import MainQuest
from app.models.task import Task
from app.models.user import User
from app.routes.deps import get_current_user
from app.templates_config import templates

router = APIRouter()


def active_main_quest_for(db: Session, user: User) -> MainQuest | None:
    return (
        db.query(MainQuest)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Character.user_id == user.id, MainQuest.status == "active")
        .first()
    )


def week_gold_coins_so_far(db: Session, main_quest_id: str, current_day_number: int) -> int:
    """Sum of Gold Coins from closed Daily Quests in the current Sub-Quest,
    not counting `current_day_number` itself (it may still be open)."""
    week_start = ((current_day_number - 1) // 7) * 7 + 1
    rows = (
        db.query(DailyQuest)
        .filter(
            DailyQuest.main_quest_id == main_quest_id,
            DailyQuest.day_number >= week_start,
            DailyQuest.day_number < current_day_number,
            DailyQuest.status == "closed",
        )
        .all()
    )
    return sum(row.gold_coins_earned for row in rows)


def create_daily_quest(
    db: Session, main_quest_id: str, day_number: int, mission_text: str, task_texts: list[str]
) -> DailyQuest:
    daily_quest = DailyQuest(
        main_quest_id=main_quest_id,
        day_number=day_number,
        date=date.today(),
        mission_text=mission_text,
        status="open",
    )
    db.add(daily_quest)
    db.flush()
    for position in range(10):
        text = task_texts[position] if position < len(task_texts) else ""
        db.add(Task(daily_quest_id=daily_quest.id, text=text, completed=False, position=position))
    db.flush()
    return daily_quest


@router.get("/quest/new")
def new_quest_form(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if active_main_quest_for(db, user) is not None:
        return RedirectResponse("/quest", status_code=303)
    return templates.TemplateResponse(request, "quest_new.html", {})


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
    if active_main_quest_for(db, user) is not None:
        return templates.TemplateResponse(
            request,
            "quest_new.html",
            {"error": "An active Main Quest already exists."},
            status_code=409,
        )

    # Reuse the user's existing Character if they have one, so level/progression
    # carries across Main Quests as the source rules intend ("Update the PC
    # data... Make a new adventure" — Chapter 5). Only create a fresh one the
    # first time.
    character = db.query(Character).filter(Character.user_id == user.id).first()
    if character is None:
        character = Character(user_id=user.id, name=character_name)
        db.add(character)
    character.name = character_name
    character.description = character_description
    character.hp = 0  # fresh HP for a new adventure
    db.flush()

    main_quest = MainQuest(
        character_id=character.id,
        objective=objective,
        major_award=major_award,
        minor_award=minor_award,
        start_date=date.today(),
        status="active",
    )
    db.add(main_quest)
    db.flush()

    create_daily_quest(db, main_quest.id, day_number=1, mission_text="", task_texts=[])

    db.commit()

    return RedirectResponse("/quest", status_code=303)


@router.get("/quest")
def quest_page(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    main_quest = active_main_quest_for(db, user)
    if main_quest is None:
        return templates.TemplateResponse(request, "quest.html", {"character": None})

    character = main_quest.character
    daily_quest = (
        db.query(DailyQuest)
        .filter(DailyQuest.main_quest_id == main_quest.id, DailyQuest.status == "open")
        .order_by(DailyQuest.day_number.desc())
        .first()
    )
    week_gold_coins = week_gold_coins_so_far(db, main_quest.id, daily_quest.day_number if daily_quest else 1)

    return templates.TemplateResponse(
        request,
        "quest.html",
        {
            "character": character,
            "daily_quest": daily_quest,
            "week_gold_coins": week_gold_coins,
        },
    )
