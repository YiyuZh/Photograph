"""workflow enhancements: reference task link and per-package frame selection

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE tasks ADD COLUMN reference_task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL"
    )
    op.add_column("packages", sa.Column("selected_frames", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("packages") as batch_op:
        batch_op.drop_column("selected_frames")
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_column("reference_task_id")
