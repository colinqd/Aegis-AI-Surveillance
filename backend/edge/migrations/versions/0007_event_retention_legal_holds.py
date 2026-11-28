"""Event-aware retention policies and explicit recording legal holds.

Revision ID: 0007_event_retention_legal_holds
Revises: 0006_storage_quota_reservations
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_event_retention_legal_holds"
down_revision = "0006_storage_quota_reservations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "site_event_retention_policies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("retention_days", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("site_id", "event_type", "severity", name="uq_site_event_retention_policy"),
        sa.CheckConstraint("retention_days >= 1 AND retention_days <= 3650", name="ck_event_retention_days_range"),
    )
    op.create_index("ix_site_event_retention_policies_site_id", "site_event_retention_policies", ["site_id"])

    op.create_table(
        "site_event_retention_policy_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("retention_days", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_site_event_retention_policy_audit_site_id", "site_event_retention_policy_audit", ["site_id"])

    op.create_table(
        "recording_legal_holds",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("segment_id", sa.String(36), sa.ForeignKey("recording_segments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("device_id", sa.String(36), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("placed_by", sa.String(128), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("released_at", sa.DateTime(timezone=True)),
        sa.Column("released_by", sa.String(128)),
        sa.Column("release_reason", sa.Text()),
        sa.CheckConstraint(
            "(released_at IS NULL AND released_by IS NULL AND release_reason IS NULL) OR "
            "(released_at IS NOT NULL AND released_by IS NOT NULL AND release_reason IS NOT NULL)",
            name="ck_recording_legal_hold_release_fields",
        ),
    )
    for col in ("segment_id", "site_id", "device_id", "released_at"):
        op.create_index(f"ix_recording_legal_holds_{col}", "recording_legal_holds", [col])


def downgrade():
    for col in ("released_at", "device_id", "site_id", "segment_id"):
        op.drop_index(f"ix_recording_legal_holds_{col}", table_name="recording_legal_holds")
    op.drop_table("recording_legal_holds")
    op.drop_index("ix_site_event_retention_policy_audit_site_id", table_name="site_event_retention_policy_audit")
    op.drop_table("site_event_retention_policy_audit")
    op.drop_index("ix_site_event_retention_policies_site_id", table_name="site_event_retention_policies")
    op.drop_table("site_event_retention_policies")
