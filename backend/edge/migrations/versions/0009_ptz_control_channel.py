"""PTZ command channel and executor state.

Revision ID: 0009_ptz_control_channel
Revises: 0008_site_admin_rbac
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_ptz_control_channel"
down_revision = "0008_site_admin_rbac"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ptz_commands",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("device_id", sa.String(36), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("track_id", sa.String(128)),
        sa.Column("pan_target_deg", sa.Float()),
        sa.Column("tilt_target_deg", sa.Float()),
        sa.Column("valid_for_ms", sa.Integer(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.CheckConstraint("mode IN ('TRACK','MANUAL','HOME','STOP')", name="ck_ptz_commands_mode"),
        sa.CheckConstraint(
            "status IN ('pending','consumed','expired')", name="ck_ptz_commands_status"
        ),
    )
    for column in ("site_id", "device_id", "expires_at"):
        op.create_index(f"ix_ptz_commands_{column}", "ptz_commands", [column])

    op.create_table(
        "ptz_states",
        sa.Column("device_id", sa.String(36), primary_key=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("command_id", sa.String(64)),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("pan_deg", sa.Float()),
        sa.Column("tilt_deg", sa.Float()),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_ptz_states_site_id", "ptz_states", ["site_id"])


def downgrade():
    op.drop_index("ix_ptz_states_site_id", table_name="ptz_states")
    op.drop_table("ptz_states")
    for column in ("expires_at", "device_id", "site_id"):
        op.drop_index(f"ix_ptz_commands_{column}", table_name="ptz_commands")
    op.drop_table("ptz_commands")
