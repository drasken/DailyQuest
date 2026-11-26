"""Run Alembic migrations programmatically (at app startup)."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.db import DATABASE_URL, engine

BACKEND_DIR = Path(__file__).resolve().parent.parent


class LegacyDatabaseError(RuntimeError):
    pass


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    return cfg


def upgrade_to_head() -> None:
    tables = set(inspect(engine).get_table_names())
    if tables and "alembic_version" not in tables:
        # Created by the pre-Alembic create_all() era (before 2026-11-26). Its
        # schema can't be upgraded reliably; it only ever held test data.
        raise LegacyDatabaseError(
            f"The database at {DATABASE_URL} predates migrations. Delete it once "
            "(see README: 'Resetting local data') and restart."
        )
    command.upgrade(alembic_config(), "head")
