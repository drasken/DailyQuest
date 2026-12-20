"""no guests: delete Guest accounts, then require email and password

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20

Hand-written. Guest accounts (no email or no password) were abandoned on
2026-12-20: accounts are now created only at sign-up, with an invite code.

1. Every Guest is deleted with everything it owns. env.py turns foreign keys
   off during migrations (so batch rebuilds can't cascade-delete rows), so
   ON DELETE CASCADE doesn't run here: children are deleted explicitly,
   deepest first.
2. users.email and users.password_hash become NOT NULL (a batch rebuild of
   the users table), so the database itself refuses a half-made account.

Downgrade makes the columns nullable again; deleted Guests can't come back.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0004'
down_revision: Union[str, None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GUESTS = "SELECT id FROM users WHERE email IS NULL OR password_hash IS NULL"
CHARACTERS = f"SELECT id FROM characters WHERE user_id IN ({GUESTS})"
MAIN_QUESTS = f"SELECT id FROM main_quests WHERE character_id IN ({CHARACTERS})"
DAILY_QUESTS = f"SELECT id FROM daily_quests WHERE main_quest_id IN ({MAIN_QUESTS})"


def upgrade() -> None:
    for statement in (
        f"DELETE FROM tasks WHERE daily_quest_id IN ({DAILY_QUESTS})",
        f"DELETE FROM daily_quests WHERE main_quest_id IN ({MAIN_QUESTS})",
        f"DELETE FROM sub_quest_results WHERE main_quest_id IN ({MAIN_QUESTS})",
        f"DELETE FROM main_quests WHERE character_id IN ({CHARACTERS})",
        f"DELETE FROM characters WHERE user_id IN ({GUESTS})",
        f"DELETE FROM sessions WHERE user_id IN ({GUESTS})",
        f"UPDATE invites SET used_by = NULL WHERE used_by IN ({GUESTS})",
        "DELETE FROM users WHERE email IS NULL OR password_hash IS NULL",
    ):
        op.execute(statement)

    with op.batch_alter_table('users') as batch_op:
        batch_op.alter_column('email', existing_type=sa.String(), nullable=False)
        batch_op.alter_column('password_hash', existing_type=sa.String(), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.alter_column('email', existing_type=sa.String(), nullable=True)
        batch_op.alter_column('password_hash', existing_type=sa.String(), nullable=True)
