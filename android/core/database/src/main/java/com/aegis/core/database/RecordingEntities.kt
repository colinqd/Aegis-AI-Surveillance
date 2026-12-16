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
    val linkedAtEpochMs: Long = System.currentTimeMillis(),
    /** Null until Edge has acknowledged this exact event/segment relationship. */
    val edgeLinkedAtEpochMs: Long? = null
)

@Entity(
    tableName = "recording_upload_jobs",
    indices = [
        Index(value = ["state", "createdAtEpochMs"]),
        Index(value = ["nextAttemptAtEpochMs"])
    ]
)
data class RecordingUploadJob(
    @PrimaryKey val segmentId: String,
    val state: String = STATE_WAITING_CONFIG,
    val attemptCount: Int = 0,
    val nextAttemptAtEpochMs: Long = 0L,
    val lastError: String? = null,
    val remotePath: String? = null,
    val createdAtEpochMs: Long = System.currentTimeMillis(),
    val uploadedAtEpochMs: Long? = null
) {
    companion object {
        const val STATE_WAITING_CONFIG = "WAITING_CONFIG"
        const val STATE_PENDING = "PENDING"
        const val STATE_UPLOADING = "UPLOADING"
        const val STATE_RETRY = "RETRY"
        const val STATE_UPLOADED = "UPLOADED"
        const val STATE_FAILED = "FAILED"

        /**
         * Terminal state for a job whose local media file no longer exists.
         *
         * Unlike [STATE_FAILED], this state carries no evidence that has to be preserved, so it
         * must not protect the segment from retention cleanup. Keeping the two states distinct
         * prevents an orphaned segment from becoming permanently uncollectable.
         */
        const val STATE_MISSING_LOCAL_FILE = "MISSING_LOCAL_FILE"
    }
}
