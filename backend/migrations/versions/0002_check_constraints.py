"""check constraints on status values and numeric ranges

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27

Hand-written: autogenerate doesn't detect CHECK constraints. SQLite can't add
a constraint in place, so each table is rebuilt in batch mode; env.py turns
foreign keys off meanwhile so the rebuild can't cascade-delete child rows.
"""
from typing import Sequence, Union

from alembic import op

revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# table -> [(constraint name as created by the naming convention, condition)]
CHECKS = {
    'characters': [
        ('ck_characters_hp_range', 'hp BETWEEN 0 AND 3'),
        ('ck_characters_level_positive', 'level >= 1'),
    ],
    'main_quests': [
        ('ck_main_quests_status_valid', "status IN ('active', 'completed', 'failed')"),
    ],
    'daily_quests': [
        ('ck_daily_quests_status_valid', "status IN ('open', 'closed')"),
        ('ck_daily_quests_day_number_range', 'day_number BETWEEN 1 AND 28'),
        ('ck_daily_quests_tasks_completed_range', 'tasks_completed IS NULL OR tasks_completed BETWEEN 0 AND 10'),
        ('ck_daily_quests_gold_range', 'gold_coins_earned BETWEEN 0 AND 3'),
    ],
    'sub_quest_results': [
        ('ck_sub_quest_results_week_number_range', 'week_number BETWEEN 1 AND 4'),
        ('ck_sub_quest_results_platinum_range', 'platinum_coins_earned BETWEEN 0 AND 3'),
    ],
    'tasks': [
        ('ck_tasks_position_range', 'position BETWEEN 0 AND 9'),
    ],
}


def upgrade() -> None:
    for table, checks in CHECKS.items():
        with op.batch_alter_table(table) as batch_op:
            for name, condition in checks:
                batch_op.create_check_constraint(op.f(name), condition)


def downgrade() -> None:
    for table, checks in CHECKS.items():
        with op.batch_alter_table(table) as batch_op:
            for name, _ in checks:
                batch_op.drop_constraint(op.f(name), type_='check')
