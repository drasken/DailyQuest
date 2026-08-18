from pathlib import Path

from fastapi import FastAPI
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import models  # noqa: F401 - ensures models are registered before create_all
from app.api import daily_quests, log, main_quests
from app.db import Base, engine

app = FastAPI(title="DailyQuestRPG")

Base.metadata.create_all(bind=engine)

app.include_router(main_quests.router)
app.include_router(daily_quests.router)
app.include_router(log.router)


@app.get("/health")
def health():
    return {"status": "ok"}


static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

    @app.exception_handler(StarletteHTTPException)
    async def spa_fallback(request, exc):
        # Vue Router uses HTML5 history mode, so a direct load/refresh of a
        # client-side route (e.g. /quest) has no matching static file and
        # would otherwise 404. Serve the SPA shell for any non-API path and
        # let Vue Router take over; leave real API 404s untouched.
        if exc.status_code == 404 and not request.url.path.startswith("/api"):
            return FileResponse(static_dir / "index.html")
        return await http_exception_handler(request, exc)
