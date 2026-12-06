"""Migrations against a database that already holds a game: no data loss,
constraints enforced afterwards."""

import sqlite3

import pytest
from alembic import command
from sqlalchemy import create_engine, event

from app.db import _set_sqlite_pragmas
from app.migrate import alembic_config


def _engine(path):
    eng = create_engine(f"sqlite:///{path}")
    event.listen(eng, "connect", _set_sqlite_pragmas)  # same pragmas as the app: foreign_keys=ON
    return eng


def _upgrade(eng, revision):
    cfg = alembic_config()
    cfg.set_main_option("sqlalchemy.url", str(eng.url))
    with eng.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, revision)


def _seed(path):
    with sqlite3.connect(path) as db:
        db.executescript("""
            INSERT INTO users (id) VALUES ('u1');
            INSERT INTO characters (id, user_id, name, description, level, hp) VALUES ('c1', 'u1', 'Hero', '', 1, 1);
            INSERT INTO main_quests (id, character_id, objective, major_award, minor_award, start_date, created_at, status)
                VALUES ('m1', 'c1', 'o', 'a', 'b', '2026-01-01', '2026-01-01 00:00:00', 'active');
            INSERT INTO daily_quests (id, main_quest_id, day_number, opened_on, status, mission_text, gold_coins_earned, hp_damage_taken)
                VALUES ('d1', 'm1', 1, '2026-01-01', 'open', 'm', 0, 0);
            INSERT INTO tasks (id, daily_quest_id, text, completed, position) VALUES ('t1', 'd1', 'x', 0, 0);
            INSERT INTO sub_quest_results (id, main_quest_id, week_number, gold_coins_sum, platinum_coins_earned, hp_healed)
                VALUES ('s1', 'm1', 1, 21, 3, 0);
        """)


TABLES = ["users", "characters", "main_quests", "daily_quests", "tasks", "sub_quest_results"]


def test_upgrade_keeps_all_rows_of_an_existing_game(tmp_path):
    path = tmp_path / "game.db"
    eng = _engine(path)
    _upgrade(eng, "0001")
    _seed(path)
    _upgrade(eng, "head")
    with sqlite3.connect(path) as db:
        counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
        assert counts == dict.fromkeys(TABLES, 1)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    # The migration must leave foreign keys enforced on pooled connections.
    with eng.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE characters SET hp = 4",
        "UPDATE main_quests SET status = 'paused'",
        "UPDATE daily_quests SET day_number = 29",
        "UPDATE daily_quests SET tasks_completed = 11",
        "UPDATE tasks SET position = 10",
        "UPDATE sub_quest_results SET week_number = 5",
    ],
)
def test_constraints_reject_invalid_values(tmp_path, statement):
    path = tmp_path / "game.db"
    _upgrade(_engine(path), "0001")
    _seed(path)
    _upgrade(_engine(path), "head")
    with sqlite3.connect(path) as db, pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        db.execute(statement)
