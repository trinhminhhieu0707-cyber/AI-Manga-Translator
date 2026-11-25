"""initial schema

Revision ID: 0001_initial
Revises: 
Create Date: 2026-11-22 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0001_initial'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Projects table
    op.create_table(
        'projects',
        sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('source_language', sa.String(length=10), server_default='auto', nullable=False),
        sa.Column('target_language', sa.String(length=10), server_default='vi', nullable=False),
        sa.Column('reading_direction', sa.String(length=10), server_default='rtl', nullable=False),
        sa.Column('translation_style', sa.String(length=50), server_default='default', nullable=False),
        sa.Column('character_notes', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='active', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )

    # 2. Chapters table
    op.create_table(
        'chapters',
        sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
        sa.Column('project_id', sa.String(length=36), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('chapter_number', sa.Integer(), nullable=False),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='active', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('project_id', 'chapter_number', name='uq_chapters_project_chapter_number'),
    )
    op.create_index('ix_chapters_project_id', 'chapters', ['project_id'])

    # 3. Pages table
    op.create_table(
        'pages',
        sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
        sa.Column('chapter_id', sa.String(length=36), sa.ForeignKey('chapters.id', ondelete='CASCADE'), nullable=False),
        sa.Column('page_number', sa.Integer(), nullable=False),
        sa.Column('original_path', sa.String(length=500), nullable=False),
        sa.Column('original_filename', sa.String(length=255), nullable=False),
        sa.Column('width', sa.Integer(), nullable=False),
        sa.Column('height', sa.Integer(), nullable=False),
        sa.Column('file_size', sa.Integer(), nullable=False),
        sa.Column('checksum', sa.String(length=64), nullable=False),
        sa.Column('detected_source_language', sa.String(length=10), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('chapter_id', 'page_number', name='uq_pages_chapter_page_number'),
    )
    op.create_index('ix_pages_chapter_id', 'pages', ['chapter_id'])

    # 4. Assets table
    op.create_table(
        'assets',
        sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
        sa.Column('page_id', sa.String(length=36), sa.ForeignKey('pages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('asset_type', sa.String(length=30), nullable=False),
        sa.Column('file_path', sa.String(length=500), nullable=False),
        sa.Column('mime_type', sa.String(length=100), nullable=False),
        sa.Column('checksum', sa.String(length=64), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_assets_page_id', 'assets', ['page_id'])

    # 5. Processing jobs table
    op.create_table(
        'processing_jobs',
        sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
        sa.Column('chapter_id', sa.String(length=36), sa.ForeignKey('chapters.id', ondelete='SET NULL'), nullable=True),
        sa.Column('page_id', sa.String(length=36), sa.ForeignKey('pages.id', ondelete='SET NULL'), nullable=True),
        sa.Column('parent_job_id', sa.String(length=36), sa.ForeignKey('processing_jobs.id', ondelete='CASCADE'), nullable=True),
        sa.Column('job_type', sa.String(length=50), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),
        sa.Column('current_stage', sa.String(length=50), nullable=True),
        sa.Column('progress', sa.Integer(), server_default='0', nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('retry_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_processing_jobs_chapter_id', 'processing_jobs', ['chapter_id'])
    op.create_index('ix_processing_jobs_page_id', 'processing_jobs', ['page_id'])


def downgrade() -> None:
    op.drop_table('processing_jobs')
    op.drop_table('assets')
    op.drop_table('pages')
    op.drop_table('chapters')
    op.drop_table('projects')

