"""Durable upload quota reservations.
Revision ID: 0006_storage_quota_reservations
Revises: 0005_site_storage_policy
"""
from alembic import op
import sqlalchemy as sa
revision="0006_storage_quota_reservations"
down_revision="0005_site_storage_policy"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("storage_quota_reservations",
        sa.Column("segment_id",sa.String(36),primary_key=True),
        sa.Column("site_id",sa.String(36),nullable=False),
        sa.Column("device_id",sa.String(36),nullable=False),
        sa.Column("reserved_bytes",sa.BigInteger(),nullable=False),
        sa.Column("actual_bytes",sa.BigInteger(),nullable=True),
        sa.Column("status",sa.String(16),nullable=False,server_default="ACTIVE"),
        sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.Column("updated_at",sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.Column("committed_at",sa.DateTime(timezone=True)),
        sa.Column("released_at",sa.DateTime(timezone=True)),
        sa.CheckConstraint("reserved_bytes > 0",name="ck_storage_reservation_positive_bytes"),
        sa.CheckConstraint("status IN ('ACTIVE','COMMITTED','RELEASED','EXPIRED')",name="ck_storage_reservation_status"))
    for col in ("site_id","device_id","status","expires_at"):
        op.create_index(f"ix_storage_quota_reservations_{col}","storage_quota_reservations",[col])
def downgrade():
    for col in ("expires_at","status","device_id","site_id"):
        op.drop_index(f"ix_storage_quota_reservations_{col}",table_name="storage_quota_reservations")
    op.drop_table("storage_quota_reservations")
