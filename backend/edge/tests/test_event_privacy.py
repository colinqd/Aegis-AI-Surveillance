import os
os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from datetime import datetime, timezone
from types import SimpleNamespace
from aegis_edge.routers.events import central_payload


def test_central_payload_uses_scalar_allowlist_only():
    event = SimpleNamespace(
        id="event-1",
        site_id="site-1",
        device_id="device-1",
        event_type="person_detected",
        severity="medium",
        confidence=0.91,
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ended_at=None,
        metadata_json={
            "summary": "Person detected",
            "zone": "front-door",
            "object_class": "person",
            "duration_seconds": 4.5,
            "face_embedding": [0.1, 0.2, 0.3],
            "recording_path": "/nas/private/video.mp4",
            "summary_extra": {"private": "must-not-escape"},
            "summary": {"nested": "must-not-escape"},
        },
    )
    payload = central_payload(event)
    assert payload["summary"] == {
        "zone": "front-door",
        "object_class": "person",
        "duration_seconds": 4.5,
    }
    serialized = str(payload)
    assert "face_embedding" not in serialized
    assert "recording_path" not in serialized
    assert "/nas/private" not in serialized
