"""Safe NAS recording retention lifecycle.

Revision ID: 0003_safe_recording_retention
Revises: 0002_recording_index
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_safe_recording_retention"
down_revision = "0002_recording_index"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("recording_segments", sa.Column("trashed_path", sa.String(1024), nullable=True))
    op.add_column("recording_segments", sa.Column("trashed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("recording_segments", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_recording_segments_trashed_at", "recording_segments", ["trashed_at"])
    op.create_table(
        "recording_retention_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("segment_id", sa.String(36), nullable=False, index=True),
        sa.Column("site_id", sa.String(36), nullable=False, index=True),
        sa.Column("device_id", sa.String(36), nullable=False, index=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("original_path", sa.String(1024), nullable=True),
        sa.Column("trash_path", sa.String(1024), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("recording_retention_audit")
    op.drop_index("ix_recording_segments_trashed_at", table_name="recording_segments")
    op.drop_column("recording_segments", "deleted_at")
    op.drop_column("recording_segments", "trashed_at")
    op.drop_column("recording_segments", "trashed_path")
