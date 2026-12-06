from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.user import User
from app.routes.deps import get_current_user
from app.routes.main_quest import active_main_quest_for
from app.templates_config import templates

router = APIRouter()


@router.get("/")
def home(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    has_active_quest = active_main_quest_for(db, user) is not None
    return templates.TemplateResponse(request, "home.html", {"has_active_quest": has_active_quest, "user": user})


@router.get("/settings")
def settings_page(request: Request, user: User = Depends(get_current_user)):
    return templates.TemplateResponse(request, "settings.html", {"user": user})


# Public pages (listed in session_middleware.PUBLIC_PATHS): readable before
# choosing Guest or Log In.
@router.get("/about")
def about_page(request: Request):
    return templates.TemplateResponse(request, "about.html", {})


@router.get("/rules")
def rules_page(request: Request):
    return templates.TemplateResponse(request, "rules.html", {})


@router.get("/privacy")
def privacy_page(request: Request):
    return templates.TemplateResponse(request, "privacy.html", {})
