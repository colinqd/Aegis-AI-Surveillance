import json
import math
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import Device, Event, OutboxEvent
from aegis_edge.schemas import EventRequest, EventResponse
from aegis_edge.security import authenticate_device

router = APIRouter(prefix="/api/v1/events", tags=["events"])

# Central receives only this explicit allowlist. Local metadata/evidence never enters the outbox.
CENTRAL_SUMMARY_KEYS = {"summary", "zone", "object_class", "duration_seconds"}


def central_payload(event: Event) -> dict:
    metadata = event.metadata_json or {}
    safe_summary: dict = {}
    # Never copy arbitrary nested values to Central: a summary field could
    # otherwise carry a path, biometric value, or other sensitive data.
    if isinstance(metadata.get("summary"), str):
        safe_summary["summary"] = metadata["summary"][:240]
    for key in ("zone", "object_class"):
        if isinstance(metadata.get(key), str):
            safe_summary[key] = metadata[key][:64]
    duration = metadata.get("duration_seconds")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and math.isfinite(duration):
        safe_summary["duration_seconds"] = max(0, min(float(duration), 86400))
    return {
        "event_id": event.id,
        "site_id": event.site_id,
        "device_id": event.device_id,
        "event_type": event.event_type,
        "severity": event.severity,
        "confidence": event.confidence,
        "started_at": event.started_at.isoformat(),
        "ended_at": event.ended_at.isoformat() if event.ended_at else None,
        "summary": safe_summary,
    }


@router.post("", response_model=EventResponse, status_code=202)
def ingest_event(
    payload: EventRequest,
    device: Device = Depends(authenticate_device),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    if not idempotency_key or len(idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="valid_idempotency_key_required")
    if payload.ended_at and payload.ended_at < payload.started_at:
        raise HTTPException(status_code=422, detail="ended_at_before_started_at")
    encoded = json.dumps(payload.metadata, ensure_ascii=False).encode()
    if len(encoded) > get_settings().max_event_payload_bytes:
        raise HTTPException(status_code=413, detail="event_metadata_too_large")

    existing = db.scalar(select(Event).where(
        Event.device_id == device.id,
        Event.idempotency_key == idempotency_key,
    ))
    if existing:
        return EventResponse(event_id=existing.id, accepted=True, duplicate=True)

    event = Event(
        id=payload.event_id,
        site_id=device.site_id,
        device_id=device.id,
        idempotency_key=idempotency_key,
        event_type=payload.event_type,
        severity=payload.severity,
        confidence=payload.confidence,
        started_at=payload.started_at,
        ended_at=payload.ended_at,
        model_id=payload.model_id,
        model_version=payload.model_version,
        metadata_json=payload.metadata,
    )
    db.add(event)
    db.flush()
    db.add(OutboxEvent(event_id=event.id, payload=central_payload(event), status="pending"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(Event).where(
            Event.device_id == device.id,
            Event.idempotency_key == idempotency_key,
        ))
        if existing:
            return EventResponse(event_id=existing.id, accepted=True, duplicate=True)
        raise
    return EventResponse(event_id=event.id, accepted=True, duplicate=False)
