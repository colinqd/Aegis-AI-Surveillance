package com.aegis.core.recording

import androidx.room.withTransaction
import com.aegis.core.database.AegisDatabase
import com.aegis.core.database.RecordingEventSegment
import com.aegis.core.database.RecordingEventWindow
import com.aegis.core.database.RecordingSegment
import com.aegis.core.database.RecordingUploadJob

/**
 * Persists local-only recording metadata and pins every segment intersecting an event window.
 * Event windows are durable, so a segment finalized after an event is linked as well.
 */
class RecordingSegmentStore(private val database: AegisDatabase) {
    suspend fun recordFinalized(segment: FinalizedSegment) {
        val segmentId = segment.file.nameWithoutExtension
        database.withTransaction {
            database.recordingSegmentDao().insertIfAbsent(
                RecordingSegment(
                    segmentId = segmentId,
                    localPath = segment.file.absolutePath,
                    startedAtEpochMs = segment.startedAtEpochMs,
                    endedAtEpochMs = segment.endedAtEpochMs,
                    durationMillis = segment.durationMillis,
                    sizeBytes = segment.sizeBytes,
                    sha256 = segment.sha256,
                    codecMime = segment.videoMimeType
                )
            )
            database.recordingUploadDao().enqueue(RecordingUploadJob(segmentId = segmentId))
            val windows = database.recordingEventDao().windowsOverlappingSegment(
                segment.startedAtEpochMs,
                segment.endedAtEpochMs
            )
            if (windows.isNotEmpty()) {
                database.recordingEventDao().insertLinks(
                    windows.map { RecordingEventSegment(it.eventId, segmentId) }
                )
                database.recordingSegmentDao().setState(
                    segmentId,
                    RecordingSegment.STATE_PINNED
                )
            }
        }
    }

    suspend fun captureEvent(
        eventId: String,
        eventAtEpochMs: Long,
        preRollSeconds: Int = 10,
        postRollSeconds: Int = 20
    ) {
        require(eventId.isNotBlank()) { "eventId must not be blank" }
        require(preRollSeconds in 0..120) { "preRollSeconds must be between 0 and 120" }
        require(postRollSeconds in 0..600) { "postRollSeconds must be between 0 and 600" }
        val windowStart = eventAtEpochMs - preRollSeconds * 1_000L
        val windowEnd = eventAtEpochMs + postRollSeconds * 1_000L

        database.withTransaction {
            database.recordingEventDao().insertWindow(
                RecordingEventWindow(
                    eventId = eventId,
                    eventAtEpochMs = eventAtEpochMs,
                    preRollStartEpochMs = windowStart,
                    postRollEndEpochMs = windowEnd
                )
            )
            val segments = database.recordingSegmentDao().overlapping(windowStart, windowEnd)
            if (segments.isNotEmpty()) {
                database.recordingEventDao().insertLinks(
                    segments.map { RecordingEventSegment(eventId, it.segmentId) }
                )
                segments.forEach {
                    database.recordingSegmentDao().setState(
                        it.segmentId,
                        RecordingSegment.STATE_PINNED
                    )
                }
            }
        }
    }
}
