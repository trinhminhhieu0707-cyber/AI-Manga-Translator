"""add worker heartbeat table

Revision ID: 0002_worker_heartbeat
Revises: 0001_initial
Create Date: 2026-11-23 22:15:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0002_worker_heartbeat'
down_revision: Union[str, None] = '0001_initial'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'worker_heartbeats',
        sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
        sa.Column('worker_name', sa.String(length=50), nullable=False),
        sa.Column('last_heartbeat', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='online', nullable=False),
        sa.UniqueConstraint('worker_name', name='uq_worker_heartbeats_name'),
    )
    op.create_index('ix_worker_heartbeats_last_heartbeat', 'worker_heartbeats', ['last_heartbeat'])


def downgrade() -> None:
    op.drop_index('ix_worker_heartbeats_last_heartbeat', table_name='worker_heartbeats')
    op.drop_table('worker_heartbeats')

