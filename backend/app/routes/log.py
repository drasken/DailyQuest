from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models.character import Character
from app.models.main_quest import MainQuest
from app.models.status import DailyQuestStatus
from app.models.user import User
from app.routes.deps import get_current_user
from app.templates_config import templates

router = APIRouter()


@router.get("/log")
def log_page(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Grouped by Main Quest, newest first: day/week numbers restart at 1 for
    # every Main Quest, so one flat list would interleave different quests.
    # selectinload fetches all days/weeks in 2 extra queries total (not per quest).
    main_quests = (
        db.query(MainQuest)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Character.user_id == user.id)
        .options(selectinload(MainQuest.daily_quests), selectinload(MainQuest.sub_quest_results))
        .order_by(MainQuest.created_at.desc())
        .all()
    )
    sections = [
        {
            "main_quest": mq,
            "daily_quests": [d for d in reversed(mq.daily_quests) if d.status == DailyQuestStatus.CLOSED],
            "sub_quest_results": list(reversed(mq.sub_quest_results)),
        }
        for mq in main_quests
    ]
    return templates.TemplateResponse(request, "log.html", {"sections": sections})
