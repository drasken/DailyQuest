import os
from pathlib import Path

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./dailyquest.db")

_raw_path = DATABASE_URL.removeprefix("sqlite:///") if DATABASE_URL.startswith("sqlite:///") else ""
_SQLITE_FILE = bool(_raw_path) and _raw_path != ":memory:"
if _SQLITE_FILE:
    Path(_raw_path).parent.mkdir(parents=True, exist_ok=True)

_engine_options: dict = {
    "connect_args": {"check_same_thread": False},
    # Error messages must not carry the statement's values (journal text,
    # emails, password hashes): uvicorn writes them to the log.
    "hide_parameters": True,
}
if _SQLITE_FILE:
    # A new SQLite connection per checkout instead of a shared pool of 15.
    # With the pool, a burst of requests froze the app: requests held a
    # connection while waiting for a worker thread, threads waited for a
    # connection, until the 30 s timeout. Opening a SQLite file is cheap.
    # (An in-memory database lives in one connection, so it keeps the pool.)
    _engine_options["poolclass"] = NullPool

engine = create_engine(DATABASE_URL, **_engine_options)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    # Wait up to 5s for a lock instead of failing immediately, and trade a
    # small durability window (survives app crashes, not OS/power loss) for
    # faster writes — standard pairing with WAL mode.
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA synchronous=NORMAL")
    # SQLite ignores foreign keys (and ON DELETE CASCADE) unless asked, per connection.
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Deterministic constraint names: Alembic needs named constraints to alter
# them later on SQLite (which rebuilds tables in "batch" mode).
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
