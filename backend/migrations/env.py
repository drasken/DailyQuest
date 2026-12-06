"""Alembic environment. Uses the app's own engine (same DATABASE_URL and
SQLite pragmas). Run from backend/:  .venv/bin/alembic upgrade head"""

from alembic import context

from app import models  # noqa: F401 - registers every model on Base.metadata
from app.db import Base, engine

target_metadata = Base.metadata


class ForeignKeyViolation(RuntimeError):
    pass


def _run(connection) -> None:
    # SQLite can't ALTER most things, so batch mode rebuilds a table: copy it,
    # DROP the original, rename the copy. With foreign keys ON (app/db.py sets
    # it on every connection), that DROP cascade-deletes every child row:
    # rebuilding main_quests would wipe all days and tasks. So, as in SQLite's
    # documented ALTER procedure: foreign keys off, migrate, verify with
    # foreign_key_check, foreign keys back on. The PRAGMA is a no-op inside a
    # transaction, hence the commit before it takes effect.
    sqlite = connection.dialect.name == "sqlite"
    if sqlite:
        connection.commit()
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
            if sqlite:
                problems = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if problems:
                    raise ForeignKeyViolation(f"Migration left dangling references: {problems[:5]}")
    finally:
        if sqlite:
            connection.commit()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


def run_migrations_online() -> None:
    # Tests pass their own connection (to a scratch database) this way.
    given = context.config.attributes.get("connection")
    if given is not None:
        _run(given)
        return
    with engine.connect() as connection:
        _run(connection)


if context.is_offline_mode():
    raise SystemExit("Offline (SQL script) mode isn't supported; run against a database.")
run_migrations_online()
