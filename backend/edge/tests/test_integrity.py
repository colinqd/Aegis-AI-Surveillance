import os
from datetime import datetime, timezone
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base
from aegis_edge.models import RecordingIntegrityCheck, RecordingSegment
from aegis_edge.integrity import scan_integrity


def _db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def _segment(db, root, *, payload=b"known-video", relative=None):
    segment_id = str(uuid4())
    relative = relative or f"site/device/{segment_id}.mp4"
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    import hashlib
    segment = RecordingSegment(
        id=segment_id, site_id=str(uuid4()), device_id=str(uuid4()),
        started_at=datetime.now(timezone.utc), ended_at=datetime.now(timezone.utc),
        relative_path=relative, size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(), codec="video/avc",
        status="READY", protected=False,
    )
    db.add(segment)
    db.commit()
    return segment, path


def test_integrity_scan_reports_ok_and_orphan_without_mutating_files(tmp_path):
    engine, factory = _db()
    try:
        with factory() as db:
            segment, path = _segment(db, tmp_path)
            orphan = tmp_path / "unindexed" / "orphan.mp4"
            orphan.parent.mkdir()
            orphan.write_bytes(b"orphan")
            report = scan_integrity(db, tmp_path)
            assert report["counts"]["OK"] == 1
            assert report["counts"]["ORPHAN_FILE"] == 1
            assert path.exists() and orphan.exists()
            assert segment.integrity_status == "UNKNOWN"
            assert db.query(RecordingIntegrityCheck).count() == 0
    finally:
        engine.dispose()


def test_integrity_scan_detects_missing_size_and_hash_mismatch(tmp_path):
    engine, factory = _db()
    try:
        with factory() as db:
            missing, missing_path = _segment(db, tmp_path)
            missing_path.unlink()
            size_bad, size_path = _segment(db, tmp_path)
            size_path.write_bytes(b"x")
            hash_bad, hash_path = _segment(db, tmp_path)
            hash_path.write_bytes(b"XXXXXXXXXXX")
            report = scan_integrity(db, tmp_path)
            assert report["counts"]["MISSING"] == 1
            assert report["counts"]["SIZE_MISMATCH"] == 1
            assert report["counts"]["HASH_MISMATCH"] == 1
    finally:
        engine.dispose()


def test_integrity_apply_persists_status_and_recovery_manifest_data(tmp_path):
    engine, factory = _db()
    try:
        with factory() as db:
            segment, path = _segment(db, tmp_path)
            path.write_bytes(b"bad")
            report = scan_integrity(db, tmp_path, persist=True)
            assert report["mode"] == "recorded"
            assert segment.integrity_status == "SIZE_MISMATCH"
            assert segment.last_integrity_check_at is not None
            checks = db.query(RecordingIntegrityCheck).all()
            assert len(checks) == 1
            assert checks[0].outcome == "SIZE_MISMATCH"
            assert checks[0].run_id == report["run_id"]
    finally:
        engine.dispose()


def test_integrity_scan_rejects_path_traversal_and_symlink(tmp_path):
    engine, factory = _db()
    outside = tmp_path.parent / "outside.mp4"
    outside.write_bytes(b"outside")
    try:
        with factory() as db:
            segment, _ = _segment(db, tmp_path)
            segment.relative_path = "../outside.mp4"
            db.commit()
            report = scan_integrity(db, tmp_path)
            assert report["counts"]["PATH_UNSAFE"] == 1
            segment.relative_path = "link.mp4"
            link = tmp_path / "link.mp4"
            try:
                link.symlink_to(outside)
            except OSError:
                return
            db.commit()
            report = scan_integrity(db, tmp_path)
            assert report["counts"]["PATH_UNSAFE"] == 1
    finally:
        outside.unlink(missing_ok=True)
        engine.dispose()
