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
    # Grouped by Main Quest (newest first) rather than one flat list per entity
    # type — day/week numbers reset to 1 for every new Main Quest, so a flat
    # list ordered only by day_number/week_number interleaves entries from
    # different quests instead of keeping each quest's history together.
    main_quests = (
        db.query(MainQuest)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Character.user_id == user.id)
        .order_by(MainQuest.created_at.desc())
        .all()
    )

    sections = []
    for main_quest in main_quests:
        daily_quests = (
            db.query(DailyQuest)
            .filter(DailyQuest.main_quest_id == main_quest.id, DailyQuest.status == "closed")
            .order_by(DailyQuest.day_number.desc())
            .all()
        )
        sub_quest_results = (
            db.query(SubQuestResult)
            .filter(SubQuestResult.main_quest_id == main_quest.id)
            .order_by(SubQuestResult.week_number.desc())
            .all()
        )
        sections.append(
            {
                "main_quest": main_quest,
                "daily_quests": daily_quests,
                "sub_quest_results": sub_quest_results,
            }
        )

    return templates.TemplateResponse(request, "log.html", {"sections": sections})
