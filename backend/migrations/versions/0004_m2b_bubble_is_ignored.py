"""m2b add is_ignored column on bubbles

Revision ID: 0004_m2b_bubble_is_ignored
Revises: 0003_m2a_bubbles_ocr_runs
Create Date: 2026-11-26 14:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0004_m2b_bubble_is_ignored"
down_revision: Union[str, None] = "0003_m2a_bubbles_ocr_runs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("bubbles") as batch_op:
        batch_op.add_column(
            sa.Column("is_ignored", sa.Boolean(), server_default=sa.false(), nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("bubbles") as batch_op:
        batch_op.drop_column("is_ignored")
