package com.aegis.core.database

import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

@Entity(
    tableName = "recording_segments",
    indices = [
        Index(value = ["startedAtEpochMs", "endedAtEpochMs"]),
        Index(value = ["state"])
    ]
)
data class RecordingSegment(
    @PrimaryKey val segmentId: String,
    val localPath: String,
    val startedAtEpochMs: Long,
    val endedAtEpochMs: Long,
    val durationMillis: Long,
    val sizeBytes: Long,
    val sha256: String,
    val codecMime: String,
    val state: String = STATE_READY,
    val createdAtEpochMs: Long = System.currentTimeMillis()
) {
    companion object {
        const val STATE_READY = "READY"
        const val STATE_PINNED = "PINNED"
        const val STATE_UPLOAD_PENDING = "UPLOAD_PENDING"
        const val STATE_UPLOADED = "UPLOADED"
        const val STATE_ERROR = "ERROR"
    }
}

@Entity(
    tableName = "recording_event_windows",
    indices = [Index(value = ["preRollStartEpochMs", "postRollEndEpochMs"])]
)
data class RecordingEventWindow(
    @PrimaryKey val eventId: String,
    val eventAtEpochMs: Long,
    val preRollStartEpochMs: Long,
    val postRollEndEpochMs: Long,
    val createdAtEpochMs: Long = System.currentTimeMillis()
)

@Entity(
    tableName = "recording_event_segments",
    primaryKeys = ["eventId", "segmentId"],
    indices = [Index(value = ["segmentId"])]
)
data class RecordingEventSegment(
    val eventId: String,
    val segmentId: String,
    val linkedAtEpochMs: Long = System.currentTimeMillis()
)
