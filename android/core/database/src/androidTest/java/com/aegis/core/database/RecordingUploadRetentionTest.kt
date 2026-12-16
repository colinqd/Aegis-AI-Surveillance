package com.aegis.core.database

import androidx.room.Room
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** Exercises the actual Room SQL that decides whether the only local copy may be removed. */
class RecordingUploadRetentionTest {
    private lateinit var database: AegisDatabase

    @Before
    fun openDatabase() {
        database = Room.inMemoryDatabaseBuilder(
            InstrumentationRegistry.getInstrumentation().targetContext,
            AegisDatabase::class.java
        ).build()
    }

    @After
    fun closeDatabase() {
        database.close()
    }

    @Test
    fun waitingConfigSegmentCannotBeClaimedEvenUnderStoragePressure() = runBlocking {
        val segment = segment("waiting-config")
        database.recordingSegmentDao().insertIfAbsent(segment)
        database.recordingUploadDao().enqueue(
            RecordingUploadJob(segmentId = segment.segmentId)
        )

        val candidates = database.recordingSegmentDao().deletionCandidates(
            waitingConfigExpiryEpochMs = 0,
            forceOldest = true,
            limit = 100
        )
        assertTrue("WAITING_CONFIG is not permission to delete the only copy", candidates.isEmpty())
        assertEquals(0, database.recordingSegmentDao().claimForDeletion(segment.segmentId))
    }

    @Test
    fun failedAndRetryingJobsAlsoProtectTheSegment() = runBlocking {
        for (state in listOf(
            RecordingUploadJob.STATE_FAILED,
            RecordingUploadJob.STATE_RETRY,
            RecordingUploadJob.STATE_PENDING,
            RecordingUploadJob.STATE_UPLOADING
        )) {
            val id = "segment-$state"
            database.recordingSegmentDao().insertIfAbsent(segment(id))
            database.recordingUploadDao().enqueue(
                RecordingUploadJob(segmentId = id, state = state)
            )
            assertEquals(state, 0, database.recordingSegmentDao().claimForDeletion(id))
        }
    }

    @Test
    fun uploadedSegmentCanBeClaimed() = runBlocking {
        val segment = segment("uploaded")
        database.recordingSegmentDao().insertIfAbsent(segment)
        database.recordingUploadDao().enqueue(
            RecordingUploadJob(segmentId = segment.segmentId, state = RecordingUploadJob.STATE_UPLOADED)
        )

        assertEquals(1, database.recordingSegmentDao().claimForDeletion(segment.segmentId))
    }

    @Test
    fun manualRetryOnlyResetsFailedJobs() = runBlocking {
        val states = mapOf(
            "failed" to RecordingUploadJob.STATE_FAILED,
            "missing" to RecordingUploadJob.STATE_MISSING_LOCAL_FILE,
            "uploaded" to RecordingUploadJob.STATE_UPLOADED,
            "retry" to RecordingUploadJob.STATE_RETRY
        )
        states.forEach { (id, state) ->
            database.recordingSegmentDao().insertIfAbsent(segment(id))
            database.recordingUploadDao().enqueue(
                RecordingUploadJob(segmentId = id, state = state, attemptCount = 12)
            )
        }

        assertEquals(1, database.recordingUploadDao().retryFailedJobs(nowEpochMs = 123L))
        assertEquals(
            RecordingUploadJob.STATE_PENDING,
            database.recordingUploadDao().stateForSegment("failed")
        )
        assertEquals(
            RecordingUploadJob.STATE_MISSING_LOCAL_FILE,
            database.recordingUploadDao().stateForSegment("missing")
        )
        assertEquals(
            RecordingUploadJob.STATE_UPLOADED,
            database.recordingUploadDao().stateForSegment("uploaded")
        )
        assertEquals(
            RecordingUploadJob.STATE_RETRY,
            database.recordingUploadDao().stateForSegment("retry")
        )
    }

    @Test
    fun completedJobIsNotPrunedWhileItsSegmentStillNeedsUploadProof() = runBlocking {
        val segment = segment("uploaded-retained")
        database.recordingSegmentDao().insertIfAbsent(segment)
        database.recordingUploadDao().enqueue(
            RecordingUploadJob(
                segmentId = segment.segmentId,
                state = RecordingUploadJob.STATE_UPLOADED,
                uploadedAtEpochMs = 1L
            )
        )

        assertEquals(0, database.recordingUploadDao().deleteCompletedBefore(cutoffEpochMs = 100L))
        assertEquals(
            RecordingUploadJob.STATE_UPLOADED,
            database.recordingUploadDao().stateForSegment(segment.segmentId)
        )
    }

    @Test
    fun pinIsNotReleasedUntilEventAndEdgeLinkAreConfirmed() = runBlocking {
        val now = 10_000L
        val segment = segment("pinned").copy(state = RecordingSegment.STATE_PINNED)
        database.recordingSegmentDao().insertIfAbsent(segment)
        database.recordingUploadDao().enqueue(
            RecordingUploadJob(segmentId = segment.segmentId, state = RecordingUploadJob.STATE_UPLOADED)
        )
        database.localEventDao().upsert(
            LocalEvent(
                eventId = "event-1", eventType = "person_detected", severity = "medium",
                startedAtEpochMs = 1_000L, metadataJson = "{}",
                syncState = LocalEvent.STATE_SYNCED
            )
        )
        database.recordingEventDao().insertLinks(
            listOf(RecordingEventSegment("event-1", segment.segmentId))
        )

        assertEquals(0, database.recordingSegmentDao().releaseSyncedPins(2_000L, 100))
        assertEquals(
            RecordingSegment.STATE_PINNED,
            database.recordingSegmentDao().byId(segment.segmentId)?.state
        )

        database.recordingEventDao().markEdgeLinked("event-1", listOf(segment.segmentId), now)
        assertEquals(1, database.recordingSegmentDao().releaseSyncedPins(2_000L, 100))
        assertEquals(
            RecordingSegment.STATE_READY,
            database.recordingSegmentDao().byId(segment.segmentId)?.state
        )
    }

    @Test
    fun pendingEventKeepsPinEvenWhenLinkWasAcknowledged() = runBlocking {
        val segment = segment("pinned-pending-event").copy(state = RecordingSegment.STATE_PINNED)
        database.recordingSegmentDao().insertIfAbsent(segment)
        database.recordingUploadDao().enqueue(
            RecordingUploadJob(segmentId = segment.segmentId, state = RecordingUploadJob.STATE_UPLOADED)
        )
        database.localEventDao().upsert(
            LocalEvent(
                eventId = "event-pending", eventType = "person_detected", severity = "medium",
                startedAtEpochMs = 1_000L, metadataJson = "{}",
                syncState = LocalEvent.STATE_PENDING
            )
        )
        database.recordingEventDao().insertLinks(
            listOf(RecordingEventSegment("event-pending", segment.segmentId, edgeLinkedAtEpochMs = 5L))
        )

        assertEquals(0, database.recordingSegmentDao().releaseSyncedPins(null, 100))
    }

    @Test
    fun identityMigrationDetectsLocalOnlyAndUnconfirmedEvidence() = runBlocking {
        val localOnly = segment("local-only")
        database.recordingSegmentDao().insertIfAbsent(localOnly)
        assertEquals(1, database.recordingUploadDao().countLocalOnlySegments())

        database.recordingUploadDao().enqueue(
            RecordingUploadJob(segmentId = localOnly.segmentId, state = RecordingUploadJob.STATE_UPLOADED)
        )
        assertEquals(0, database.recordingUploadDao().countLocalOnlySegments())

        database.localEventDao().upsert(
            LocalEvent(
                eventId = "unconfirmed-event", eventType = "motion_detected", severity = "low",
                startedAtEpochMs = 1L, metadataJson = "{}", syncState = LocalEvent.STATE_SYNCED
            )
        )
        database.recordingEventDao().insertLinks(
            listOf(RecordingEventSegment("unconfirmed-event", localOnly.segmentId))
        )
        assertEquals(1, database.recordingEventDao().countUnconfirmedEdgeLinks())
        database.recordingEventDao().markEdgeLinked(
            "unconfirmed-event", listOf(localOnly.segmentId), 10L
        )
        assertEquals(0, database.recordingEventDao().countUnconfirmedEdgeLinks())
    }

    private fun segment(id: String) = RecordingSegment(
        segmentId = id,
        localPath = "/data/media/$id.mp4",
        startedAtEpochMs = 1_000L,
        endedAtEpochMs = 2_000L,
        durationMillis = 1_000L,
        sizeBytes = 1024L,
        sha256 = "a".repeat(64),
        codecMime = "video/avc"
    )
}
