"""m2a bubbles, ocr_results, processing_runs, job params and default ja language

Revision ID: 0003_m2a_bubbles_ocr_runs
Revises: 0002_worker_heartbeat
Create Date: 2026-11-25 13:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0003_m2a_bubbles_ocr_runs"
down_revision: Union[str, None] = "0002_worker_heartbeat"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Update projects.source_language server_default to 'ja' (M2 default)
    with op.batch_alter_table("projects") as batch_op:
        batch_op.alter_column(
            "source_language",
            existing_type=sa.String(length=10),
            server_default="ja",
            existing_nullable=False,
        )

    # 2. Add params JSON column on processing_jobs
    with op.batch_alter_table("processing_jobs") as batch_op:
        batch_op.add_column(sa.Column("params", sa.JSON(), nullable=True))

    # 3. Create bubbles table
    op.create_table(
        "bubbles",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column("page_id", sa.String(length=36), sa.ForeignKey("pages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("panel_id", sa.String(length=36), nullable=True),
        sa.Column("bubble_type", sa.String(length=20), server_default="unknown", nullable=False),
        sa.Column("geometry", sa.JSON(), nullable=False),
        sa.Column("mask_path", sa.String(length=500), nullable=True),
        sa.Column("reading_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("speaker_id", sa.String(length=36), nullable=True),
        sa.Column("confidence", sa.Float(), server_default="0.0", nullable=False),
        sa.Column("status", sa.String(length=30), server_default="detected", nullable=False),
        sa.Column("is_manual", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("order_locked", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_bubbles_page_id", "bubbles", ["page_id"])

    # 4. Create ocr_results table (historical records preserved)
    op.create_table(
        "ocr_results",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column("bubble_id", sa.String(length=36), sa.ForeignKey("bubbles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("provider_version", sa.String(length=50), nullable=False),
        sa.Column("source_text", sa.Text(), server_default="", nullable=False),
        sa.Column("detected_language", sa.String(length=10), nullable=True),
        sa.Column("confidence", sa.Float(), server_default="0.0", nullable=False),
        sa.Column("orientation", sa.String(length=20), server_default="unknown", nullable=False),
        sa.Column("is_manual_edit", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="valid", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ocr_results_bubble_id", "ocr_results", ["bubble_id"])
    op.create_index("ix_ocr_results_is_current", "ocr_results", ["is_current"])

    # 5. Create processing_runs table (stage caching & auditability)
    op.create_table(
        "processing_runs",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("processing_jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("page_id", sa.String(length=36), sa.ForeignKey("pages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stage_name", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=True),
        sa.Column("provider_version", sa.String(length=50), nullable=True),
        sa.Column("output_ref", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_processing_runs_job_id", "processing_runs", ["job_id"])
    op.create_index("ix_processing_runs_page_id", "processing_runs", ["page_id"])
    op.create_index("ix_processing_runs_stage_name", "processing_runs", ["stage_name"])
    op.create_index("ix_processing_runs_input_hash", "processing_runs", ["input_hash"])


def downgrade() -> None:
    op.drop_index("ix_processing_runs_input_hash", table_name="processing_runs")
    op.drop_index("ix_processing_runs_stage_name", table_name="processing_runs")
    op.drop_index("ix_processing_runs_page_id", table_name="processing_runs")
    op.drop_index("ix_processing_runs_job_id", table_name="processing_runs")
    op.drop_table("processing_runs")

    op.drop_index("ix_ocr_results_is_current", table_name="ocr_results")
    op.drop_index("ix_ocr_results_bubble_id", table_name="ocr_results")
    op.drop_table("ocr_results")

    op.drop_index("ix_bubbles_page_id", table_name="bubbles")
    op.drop_table("bubbles")

    with op.batch_alter_table("processing_jobs") as batch_op:
        batch_op.drop_column("params")

    with op.batch_alter_table("projects") as batch_op:
        batch_op.alter_column(
            "source_language",
            existing_type=sa.String(length=10),
            server_default="auto",
            existing_nullable=False,
        )

