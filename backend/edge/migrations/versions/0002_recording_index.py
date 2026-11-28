"""NAS recording index and event links."""
from alembic import op
import sqlalchemy as sa

revision = "0002_recording_index"
down_revision = "0001_edge_core"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recording_segments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("device_id", sa.String(36), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("relative_path", sa.String(1024), nullable=False, unique=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("codec", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="READY"),
        sa.Column("protected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("retention_until", sa.DateTime(timezone=True)),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_recording_segments_site_id", "recording_segments", ["site_id"])
    op.create_index("ix_recording_segments_device_id", "recording_segments", ["device_id"])
    op.create_index("ix_recording_segments_started_at", "recording_segments", ["started_at"])
    op.create_index("ix_recording_segments_status", "recording_segments", ["status"])
    op.create_index("ix_recording_segments_protected", "recording_segments", ["protected"])
    op.create_index("ix_recording_segments_retention_until", "recording_segments", ["retention_until"])
    op.create_table(
        "event_recording_segments",
        sa.Column("event_id", sa.String(36), sa.ForeignKey("events.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("segment_id", sa.String(36), sa.ForeignKey("recording_segments.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_event_recording_segments_segment_id", "event_recording_segments", ["segment_id"])


def downgrade():
    op.drop_index("ix_event_recording_segments_segment_id", table_name="event_recording_segments")
    op.drop_table("event_recording_segments")
    op.drop_index("ix_recording_segments_retention_until", table_name="recording_segments")
    op.drop_index("ix_recording_segments_protected", table_name="recording_segments")
    op.drop_index("ix_recording_segments_status", table_name="recording_segments")
    op.drop_index("ix_recording_segments_started_at", table_name="recording_segments")
    op.drop_index("ix_recording_segments_device_id", table_name="recording_segments")
    op.drop_index("ix_recording_segments_site_id", table_name="recording_segments")
    op.drop_table("recording_segments")
