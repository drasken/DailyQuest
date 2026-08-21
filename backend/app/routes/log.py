from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.character import Character
from app.models.daily_quest import DailyQuest
from app.models.main_quest import MainQuest
from app.models.sub_quest_result import SubQuestResult
from app.models.user import User
from app.routes.deps import get_current_user
from app.templates_config import templates

router = APIRouter()


@router.get("/log")
def log_page(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    main_quest_ids = [
        row_id
        for (row_id,) in db.query(MainQuest.id)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Character.user_id == user.id)
        .all()
    ]

    daily_quests = (
        db.query(DailyQuest)
        .filter(DailyQuest.main_quest_id.in_(main_quest_ids), DailyQuest.status == "closed")
        .order_by(DailyQuest.date.desc(), DailyQuest.day_number.desc())
        .all()
        if main_quest_ids
        else []
    )
    sub_quest_results = (
        db.query(SubQuestResult)
        .filter(SubQuestResult.main_quest_id.in_(main_quest_ids))
        .order_by(SubQuestResult.week_number.desc())
        .all()
        if main_quest_ids
        else []
    )
    main_quests = (
        db.query(MainQuest)
        .filter(MainQuest.id.in_(main_quest_ids), MainQuest.status != "active")
        .order_by(MainQuest.start_date.desc())
        .all()
        if main_quest_ids
        else []
    )

    return templates.TemplateResponse(
        request,
        "log.html",
        {
            "daily_quests": daily_quests,
            "sub_quest_results": sub_quest_results,
            "main_quests": main_quests,
        },
    )
