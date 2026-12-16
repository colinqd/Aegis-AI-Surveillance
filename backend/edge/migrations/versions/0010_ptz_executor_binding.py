"""PTZ executor binding.

The Android controller and the ESP32 executor are separate devices with their own
credentials. A controller posts targets addressed to itself; Edge resolves the bound
executor and delivers the command there, so neither device has to impersonate the other.

Revision ID: 0010_ptz_executor_binding
Revises: 0009_ptz_control_channel
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_ptz_executor_binding"
down_revision = "0009_ptz_control_channel"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ptz_executors",
        sa.Column("controller_device_id", sa.String(36), primary_key=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("executor_device_id", sa.String(36), nullable=False),
        sa.Column("bound_by", sa.String(36)),
        sa.Column("bound_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_ptz_executors_site_id", "ptz_executors", ["site_id"])
    op.create_index("ix_ptz_executors_executor_device_id", "ptz_executors", ["executor_device_id"])

    # Existing rows were issued before bindings existed; they stay unattributed.
    op.add_column("ptz_commands", sa.Column("controller_device_id", sa.String(36)))


def downgrade():
    op.drop_column("ptz_commands", "controller_device_id")
    op.drop_index("ix_ptz_executors_executor_device_id", table_name="ptz_executors")
    op.drop_index("ix_ptz_executors_site_id", table_name="ptz_executors")
    op.drop_table("ptz_executors")
