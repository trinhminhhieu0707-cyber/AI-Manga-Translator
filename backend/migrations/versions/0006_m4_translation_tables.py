"""m4 translation, glossary, translation_memory, and provider_configs tables

Revision ID: 0006_m4_translation_tables
Revises: 0005_m3_inpaint_assets
Create Date: 2026-12-04 12:50:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0006_m4_translation_tables"
down_revision: Union[str, None] = "0005_m3_inpaint_assets"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(
            sa.Column("context_window_pages", sa.Integer(), server_default="2", nullable=False)
        )

    with op.batch_alter_table("chapters") as batch_op:
        batch_op.add_column(
            sa.Column("translation_notes", sa.Text(), nullable=True)
        )

    op.create_table(
        "translations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("bubble_id", sa.String(length=36), nullable=False),
        sa.Column("ocr_result_id", sa.String(length=36), nullable=True),
        sa.Column("target_language", sa.String(length=10), nullable=False),
        sa.Column("translated_text", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("prompt_version", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("is_manual_edit", sa.Boolean(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["bubble_id"], ["bubbles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ocr_result_id"], ["ocr_results.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_translations_bubble_id", "translations", ["bubble_id"], unique=False)
    op.create_index("ix_translations_ocr_result_id", "translations", ["ocr_result_id"], unique=False)
    op.create_index("ix_translations_is_current", "translations", ["is_current"], unique=False)

    op.create_table(
        "glossary_entries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("source_term", sa.String(length=255), nullable=False),
        sa.Column("target_term", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("is_locked", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "source_term", name="uq_glossary_project_source_term"),
    )
    op.create_index("ix_glossary_entries_project_id", "glossary_entries", ["project_id"], unique=False)

    op.create_table(
        "translation_memory",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("source_language", sa.String(length=10), nullable=False),
        sa.Column("target_language", sa.String(length=10), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("translated_text", sa.Text(), nullable=False),
        sa.Column("confirmed_by_user", sa.Boolean(), nullable=False),
        sa.Column("usage_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_translation_memory_project_id", "translation_memory", ["project_id"], unique=False)

    op.create_table(
        "provider_configs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider_name", sa.String(length=100), nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("secret_reference", sa.String(length=120), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("privacy_acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("extra_config", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_provider_configs_provider_name", "provider_configs", ["provider_name"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_provider_configs_provider_name", table_name="provider_configs")
    op.drop_table("provider_configs")

    op.drop_index("ix_translation_memory_project_id", table_name="translation_memory")
    op.drop_table("translation_memory")

    op.drop_index("ix_glossary_entries_project_id", table_name="glossary_entries")
    op.drop_table("glossary_entries")

    op.drop_index("ix_translations_is_current", table_name="translations")
    op.drop_index("ix_translations_ocr_result_id", table_name="translations")
    op.drop_index("ix_translations_bubble_id", table_name="translations")
    op.drop_table("translations")

    with op.batch_alter_table("chapters") as batch_op:
        batch_op.drop_column("translation_notes")

    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_column("context_window_pages")

