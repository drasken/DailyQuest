from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db import get_db
from app.models.character import Character
from app.models.daily_quest import DailyQuest
from app.models.main_quest import MainQuest
from app.models.task import Task
from app.models.user import User
from app.schemas import ActiveQuestOut, MainQuestCreate

router = APIRouter(prefix="/api/main-quests", tags=["main-quests"])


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


def create_daily_quest(db: Session, main_quest_id: str, day_number: int, mission_text: str, task_texts: list[str]) -> DailyQuest:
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


def _active_main_quest_for(db: Session, user: User) -> MainQuest | None:
    return (
        db.query(MainQuest)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Character.user_id == user.id, MainQuest.status == "active")
        .first()
    )


@router.post("", response_model=ActiveQuestOut)
def create_main_quest(
    payload: MainQuestCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if _active_main_quest_for(db, user) is not None:
        raise HTTPException(status_code=409, detail="An active Main Quest already exists")

    # Reuse the user's existing Character if they have one, so level/progression
    # carries across Main Quests as the source rules intend ("Update the PC
    # data... Make a new adventure" — Chapter 5). Only create a fresh one the
    # first time.
    character = db.query(Character).filter(Character.user_id == user.id).first()
    if character is None:
        character = Character(user_id=user.id, name=payload.character_name)
        db.add(character)
    character.name = payload.character_name
    character.description = payload.character_description
    character.hp = 0  # fresh HP for a new adventure
    db.flush()

    main_quest = MainQuest(
        character_id=character.id,
        objective=payload.objective,
        major_award=payload.major_award,
        minor_award=payload.minor_award,
        start_date=date.today(),
        status="active",
    )
    db.add(main_quest)
    db.flush()

    daily_quest = create_daily_quest(db, main_quest.id, day_number=1, mission_text="", task_texts=[])

    db.commit()
    db.refresh(character)
    db.refresh(main_quest)
    db.refresh(daily_quest)

    return ActiveQuestOut(
        character=character,
        main_quest=main_quest,
        daily_quest=daily_quest,
        current_week_gold_coins=0,
    )


@router.get("/active", response_model=ActiveQuestOut | None)
def get_active_main_quest(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    main_quest = _active_main_quest_for(db, user)
    if main_quest is None:
        return None

    daily_quest = (
        db.query(DailyQuest)
        .filter(DailyQuest.main_quest_id == main_quest.id, DailyQuest.status == "open")
        .order_by(DailyQuest.day_number.desc())
        .first()
    )
    week_gold = week_gold_coins_so_far(db, main_quest.id, daily_quest.day_number if daily_quest else 1)

    return ActiveQuestOut(
        character=main_quest.character,
        main_quest=main_quest,
        daily_quest=daily_quest,
        current_week_gold_coins=week_gold,
    )
