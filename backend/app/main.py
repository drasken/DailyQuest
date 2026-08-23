from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401 - ensures models are registered before create_all
from app.db import Base, engine
from app.routes import auth, daily_quest, log, main_quest, pages
from app.session_middleware import SessionMiddleware

app = FastAPI(title="DailyQuestRPG")

Base.metadata.create_all(bind=engine)

app.add_middleware(SessionMiddleware)

app.include_router(auth.router)
app.include_router(pages.router)
app.include_router(main_quest.router)
app.include_router(daily_quest.router)
app.include_router(log.router)

app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.get("/health")
def health():
    return {"status": "ok"}
