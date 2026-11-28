"""Recording integrity scan ledger and current verification state.

Revision ID: 0004_recording_integrity
Revises: 0003_safe_recording_retention
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_recording_integrity"
down_revision = "0003_safe_recording_retention"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "recording_segments",
        sa.Column("integrity_status", sa.String(24), nullable=False, server_default="UNKNOWN"),
    )
    op.add_column(
        "recording_segments",
        sa.Column("last_integrity_check_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_recording_segments_integrity_status",
        "recording_segments",
        ["integrity_status"],
    )
    op.create_table(
        "recording_integrity_checks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(36), nullable=False, index=True),
        sa.Column("segment_id", sa.String(36), nullable=True, index=True),
        sa.Column("site_id", sa.String(36), nullable=True, index=True),
        sa.Column("device_id", sa.String(36), nullable=True, index=True),
        sa.Column("relative_path", sa.String(1024), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False, index=True),
        sa.Column("expected_size_bytes", sa.Integer(), nullable=True),
        sa.Column("actual_size_bytes", sa.Integer(), nullable=True),
        sa.Column("expected_sha256", sa.String(64), nullable=True),
        sa.Column("actual_sha256", sa.String(64), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("recording_integrity_checks")
    op.drop_index("ix_recording_segments_integrity_status", table_name="recording_segments")
    op.drop_column("recording_segments", "last_integrity_check_at")
    op.drop_column("recording_segments", "integrity_status")
