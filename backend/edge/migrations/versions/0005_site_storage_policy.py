"""Per-site storage quotas and policy audit trail.

Revision ID: 0005_site_storage_policy
Revises: 0004_recording_integrity
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_site_storage_policy"
down_revision = "0004_recording_integrity"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "site_storage_policies",
        sa.Column("site_id", sa.String(36), primary_key=True),
        sa.Column("quota_bytes", sa.BigInteger(), nullable=False),
        sa.Column("warning_percent", sa.Integer(), nullable=False, server_default="80"),
        sa.Column("critical_percent", sa.Integer(), nullable=False, server_default="90"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("quota_bytes > 0", name="ck_site_storage_quota_positive"),
        sa.CheckConstraint("warning_percent >= 1 AND warning_percent < critical_percent", name="ck_site_storage_warning_threshold"),
        sa.CheckConstraint("critical_percent <= 100", name="ck_site_storage_critical_threshold"),
    )
    op.create_table(
        "site_storage_policy_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("quota_bytes", sa.BigInteger(), nullable=False),
        sa.Column("warning_percent", sa.Integer(), nullable=False),
        sa.Column("critical_percent", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_site_storage_policy_audit_site_id", "site_storage_policy_audit", ["site_id"])


def downgrade():
    op.drop_index("ix_site_storage_policy_audit_site_id", table_name="site_storage_policy_audit")
    op.drop_table("site_storage_policy_audit")
    op.drop_table("site_storage_policies")
