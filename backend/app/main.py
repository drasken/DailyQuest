from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401 - registers every model on Base.metadata
from app.errors import install_error_handlers
from app.logging_config import configure_logging
from app.migrate import upgrade_to_head
from app.routes import account, auth, daily_quest, log, main_quest, pages
from app.security_middleware import SecurityMiddleware
from app.session_middleware import SessionMiddleware, purge_stale_sessions_and_guests

configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    upgrade_to_head()
    purge_stale_sessions_and_guests()
    yield


# No JSON API exists, so the auto-generated docs would only advertise routes.
app = FastAPI(title="DailyQuestRPG", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

# Order: the last added runs first. Security (CSRF check, headers) wraps
# everything, including the session middleware's redirects.
app.add_middleware(SessionMiddleware)
app.add_middleware(SecurityMiddleware)

install_error_handlers(app)

app.include_router(auth.router)
app.include_router(account.router)
app.include_router(pages.router)
app.include_router(main_quest.router)
app.include_router(daily_quest.router)
app.include_router(log.router)

app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.get("/health")
def health():
    return {"status": "ok"}
