"""Site users, scoped roles, and administrative audit trail.

Revision ID: 0008_site_admin_rbac
Revises: 0007_event_retention_legal_holds
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_site_admin_rbac"
down_revision = "0007_event_retention_legal_holds"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "site_users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("role", sa.String(24), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("site_id", "email", name="uq_site_users_site_email"),
        sa.CheckConstraint("role IN ('site_admin','operator','viewer')", name="ck_site_users_role"),
    )
    op.create_index("ix_site_users_site_id", "site_users", ["site_id"])
    op.create_table(
        "site_admin_audit_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("actor_user_id", sa.String(36), nullable=False),
        sa.Column("actor_role", sa.String(24), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(36)),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    for col in ("site_id", "actor_user_id", "action", "created_at"):
        op.create_index(f"ix_site_admin_audit_events_{col}", "site_admin_audit_events", [col])
    op.create_table(
        "site_capacity_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("volume_total_bytes", sa.BigInteger(), nullable=False),
        sa.Column("volume_used_bytes", sa.BigInteger(), nullable=False),
        sa.Column("volume_free_bytes", sa.BigInteger(), nullable=False),
        sa.Column("indexed_recording_bytes", sa.BigInteger(), nullable=False),
        sa.Column("reserved_bytes", sa.BigInteger(), nullable=False),
        sa.Column("quota_bytes", sa.BigInteger()),
        sa.Column("quota_enabled", sa.Boolean(), nullable=False),
        sa.Column("sampled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_site_capacity_snapshots_site_id", "site_capacity_snapshots", ["site_id"])
    op.create_index("ix_site_capacity_snapshots_sampled_at", "site_capacity_snapshots", ["sampled_at"])


def downgrade():
    op.drop_index("ix_site_capacity_snapshots_sampled_at", table_name="site_capacity_snapshots")
    op.drop_index("ix_site_capacity_snapshots_site_id", table_name="site_capacity_snapshots")
    op.drop_table("site_capacity_snapshots")
    for col in ("created_at", "action", "actor_user_id", "site_id"):
        op.drop_index(f"ix_site_admin_audit_events_{col}", table_name="site_admin_audit_events")
    op.drop_table("site_admin_audit_events")
    op.drop_index("ix_site_users_site_id", table_name="site_users")
    op.drop_table("site_users")
