import bcrypt
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session as DBSession

from app.db import get_db
from app.models.session import Session
from app.models.user import User
from app.routes.deps import get_current_user
from app.session_middleware import SESSION_COOKIE_NAME, create_session, set_session_cookie
from app.templates_config import templates

router = APIRouter()


@router.get("/welcome")
def welcome(request: Request):
    return templates.TemplateResponse(request, "welcome.html", {})


@router.post("/welcome/guest")
def continue_as_guest(db: DBSession = Depends(get_db)):
    user = User()
    db.add(user)
    db.flush()
    session = create_session(db, user)

    response = RedirectResponse("/", status_code=303)
    set_session_cookie(response, session)
    return response


@router.get("/login")
def login_form(request: Request, error: str | None = None):
    return templates.TemplateResponse(request, "login.html", {"error": error})


@router.post("/login")
def login(
    request: Request,
    email: str = Form(..., max_length=255),
    password: str = Form(..., max_length=255),
    db: DBSession = Depends(get_db),
):
    user = db.query(User).filter(User.email == email).first()
    valid = user is not None and user.password_hash is not None and bcrypt.checkpw(
        password.encode(), user.password_hash.encode()
    )
    if not valid:
        return templates.TemplateResponse(
            request, "login.html", {"error": "Invalid email or password."}, status_code=401
        )

    session = create_session(db, user)
    response = RedirectResponse("/", status_code=303)
    set_session_cookie(response, session)
    return response


@router.post("/logout")
def logout(request: Request, db: DBSession = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        db.query(Session).filter(Session.id == token).delete()
        db.commit()

    response = RedirectResponse("/welcome", status_code=303)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response


@router.post("/settings/add-credentials")
def add_credentials(
    request: Request,
    email: str = Form(..., min_length=3, max_length=255),
    password: str = Form(..., min_length=8, max_length=255),
    confirm_password: str = Form(..., min_length=8, max_length=255),
    user: User = Depends(get_current_user),
    db: DBSession = Depends(get_db),
):
    error = None
    if password != confirm_password:
        error = "Passwords do not match."
    elif db.query(User).filter(User.email == email, User.id != user.id).first() is not None:
        error = "That email is already in use."

    if error:
        return templates.TemplateResponse(request, "settings.html", {"user": user, "error": error}, status_code=400)

    user.email = email
    user.password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    db.commit()

    return templates.TemplateResponse(request, "settings.html", {"user": user, "credentials_added": True})
