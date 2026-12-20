"""The user's own data: export everything as JSON, or delete the account."""

import json
import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession
from sqlalchemy.orm import selectinload

from app import __version__, security
from app.db import get_db
from app.models.character import Character
from app.models.daily_quest import DailyQuest
from app.models.main_quest import MainQuest
from app.models.user import User
from app.routes.deps import get_current_user
from app.session_middleware import clear_session_cookie
from app.templates_config import templates
from app.timeutil import utcnow

router = APIRouter()
log = logging.getLogger("dailyquest.account")

# What a Guest (no password) types to confirm deletion.
GUEST_DELETE_CONFIRMATION = "DELETE"


def _iso(value):
    return value.isoformat() if value is not None else None


def export_data(db: DBSession, user: User) -> dict:
    """Everything the user owns, in a stable, readable shape. No password
    hash, no session data."""
    character = db.scalars(select(Character).where(Character.user_id == user.id)).first()
    quests = []
    if character is not None:
        quests = db.scalars(
            select(MainQuest)
            .where(MainQuest.character_id == character.id)
            .order_by(MainQuest.created_at)
            .options(
                selectinload(MainQuest.daily_quests).selectinload(DailyQuest.tasks),
                selectinload(MainQuest.sub_quest_results),
            )
        ).all()
    return {
        "app": "DailyQuestRPG",
        "app_version": __version__,
        "exported_at": _iso(utcnow()) + "Z",
        "account": {"email": user.email, "registered": user.is_registered},
        "character": None
        if character is None
        else {
            "name": character.name,
            "description": character.description,
            "level": character.level,
            "wounds": character.hp,
        },
        "main_quests": [
            {
                "objective": q.objective,
                "major_award": q.major_award,
                "minor_award": q.minor_award,
                "start_date": _iso(q.start_date),
                "status": q.status,
                "days": [
                    {
                        "day_number": d.day_number,
                        "date": _iso(d.quest_date),
                        "opened_on": _iso(d.opened_on),
                        "status": d.status,
                        "mission": d.mission_text,
                        "closed_on": _iso(d.closed_on),
                        "tasks_completed": d.tasks_completed,
                        "gold_coins_earned": d.gold_coins_earned,
                        "wounded": d.hp_damage_taken,
                        "tasks": [{"text": t.text, "completed": t.completed} for t in d.tasks],
                    }
                    for d in q.daily_quests
                ],
                "weeks": [
                    {
                        "week_number": w.week_number,
                        "gold_coins": w.gold_coins_sum,
                        "platinum_coins_earned": w.platinum_coins_earned,
                        "wound_healed": w.hp_healed,
                    }
                    for w in q.sub_quest_results
                ],
            }
            for q in quests
        ],
    }


@router.get("/settings/export")
def export(user: User = Depends(get_current_user), db: DBSession = Depends(get_db)):
    body = json.dumps(export_data(db, user), indent=2, ensure_ascii=False)
    filename = f"dailyquest-export-{utcnow().date().isoformat()}.json"
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@router.post("/settings/delete-account")
def delete_account(
    request: Request,
    password: str = Form("", max_length=255),
    confirmation: str = Form("", max_length=50),
    user: User = Depends(get_current_user),
    db: DBSession = Depends(get_db),
):
    """Registered accounts confirm with their password; Guests (no password)
    type DELETE. Everything the user owns goes with them (ON DELETE CASCADE)."""

    def refuse(status_code: int, error: str):
        return templates.TemplateResponse(
            request, "settings.html", {"user": user, "delete_error": error}, status_code=status_code
        )

    if user.is_registered:
        if not security.password_change_failures.try_acquire(user.id):
            log.warning("delete account rate-limited user=%s", user.id)
            return refuse(429, "Too many failed attempts. Wait 15 minutes and try again.")
        try:
            password_ok = security.verify_password(password, user.password_hash)
        except security.PasswordCheckBusy:  # not an attempt: give the slot back
            security.password_change_failures.release(user.id)
            raise
        if not password_ok:
            log.warning("delete account: wrong password user=%s", user.id)
            return refuse(400, "Password is incorrect. Your account was not deleted.")
    elif confirmation.strip() != GUEST_DELETE_CONFIRMATION:
        return refuse(400, f"Type {GUEST_DELETE_CONFIRMATION} to confirm. Your account was not deleted.")

    user_id = user.id
    db.delete(user)
    db.commit()
    log.info("account deleted user=%s", user_id)

    response = RedirectResponse("/welcome", status_code=303)
    clear_session_cookie(response, request)
    return response
