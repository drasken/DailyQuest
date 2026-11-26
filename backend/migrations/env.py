"""Alembic environment. Uses the app's own engine (same DATABASE_URL and
SQLite pragmas). Run from backend/:  .venv/bin/alembic upgrade head"""

from alembic import context

from app import models  # noqa: F401 - registers every model on Base.metadata
from app.db import Base, engine

target_metadata = Base.metadata


def run_migrations_online() -> None:
    connectable = context.config.attributes.get("connection") or engine
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite can't ALTER most things; batch mode rebuilds the table.
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline (SQL script) mode isn't supported; run against a database.")
run_migrations_online()
