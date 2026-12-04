"""m3 add status and metadata_json columns on assets

Revision ID: 0005_m3_inpaint_assets
Revises: 0004_m2b_bubble_is_ignored
Create Date: 2026-11-26 23:55:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0005_m3_inpaint_assets"
down_revision: Union[str, None] = "0004_m2b_bubble_is_ignored"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("assets") as batch_op:
        batch_op.add_column(
            sa.Column("status", sa.String(length=20), server_default="active", nullable=False)
        )
        batch_op.add_column(
            sa.Column("metadata_json", sa.JSON(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("assets") as batch_op:
        batch_op.drop_column("metadata_json")
        batch_op.drop_column("status")
