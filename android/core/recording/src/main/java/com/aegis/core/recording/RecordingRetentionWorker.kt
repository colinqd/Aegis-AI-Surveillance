package com.aegis.core.recording

import android.content.Context
import android.os.Environment
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.aegis.core.database.AegisDatabaseProvider
import com.aegis.core.database.RecordingUploadJob
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Enforces a soft local quota without deleting pinned or undelivered recordings.
 *
 * Three passes, in order of strictly decreasing safety:
 *
 *  1. segment files whose upload completed and which are past retention;
 *  2. event rows that reached Edge long enough ago that local redisplay is over;
 *  3. files the database never knew about, which no other pass would ever reclaim.
 *
 * Each pass refuses to touch anything still needed: unsynced events, unpinned undelivered
 * recordings, and files young enough to still be in flight.
 */
class RecordingRetentionWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val database = AegisDatabaseProvider.get(applicationContext)
        val segmentDao = database.recordingSegmentDao()
        val uploadDao = database.recordingUploadDao()
        val eventDao = database.localEventDao()
        val recordingEventDao = database.recordingEventDao()
        // Cheap gate: the check runs every 30 minutes, but reclaiming space is only worth doing
        // under pressure or once a day. Reading one number and returning is what makes the
        // frequent schedule affordable.
        val usedBefore = segmentDao.totalBytes()
        if (!RecordingRetentionScheduler.shouldSweepNow(
                applicationContext, usedBefore, MAX_STORAGE_BYTES
            )
        ) {
            return@withContext Result.success(workDataOf("skipped" to "under_pressure_threshold"))
        }

        segmentDao.recoverDeletionClaims()
        val now = System.currentTimeMillis()
        val expiry = now - UNCONFIGURED_RETENTION_MS

        // Event pins are temporary local protection, not a second permanent archive. Release
        // only links whose event, media and Edge association are all confirmed. Capacity mode
        // then releases oldest confirmed pins until the protected soft cap is met; unconfirmed
        // evidence is never included in that eviction set.
        segmentDao.releaseSyncedPins(now - EVENT_RETENTION_MS, PIN_RELEASE_BATCH_SIZE)
        var pinBudgetRounds = 0
        while (segmentDao.pinnedBytes() > RollingRetention.DEFAULT_MAX_PROTECTED_BYTES &&
            pinBudgetRounds < MAX_PIN_RELEASE_ROUNDS
        ) {
            val released = segmentDao.releaseSyncedPins(null, PIN_RELEASE_BATCH_SIZE)
            if (released == 0) break
            pinBudgetRounds++
        }

        var totalBytes = segmentDao.totalBytes()
        var deletedCount = 0

        while (deletedCount < MAX_DELETIONS_PER_RUN) {
            val overQuota = totalBytes > MAX_STORAGE_BYTES
            val candidates = segmentDao.deletionCandidates(
                waitingConfigExpiryEpochMs = expiry,
                forceOldest = overQuota,
                limit = BATCH_SIZE
            )
            if (candidates.isEmpty()) break

            var madeProgress = false
            for (segment in candidates) {
                // Atomically reserve the row so an event pin or upload cannot race deletion.
                if (segmentDao.claimForDeletion(segment.segmentId) == 0) continue
                val jobState = uploadDao.stateForSegment(segment.segmentId)
                val file = File(segment.localPath)
                val safeToRemove = jobState == RecordingUploadJob.STATE_UPLOADED ||
                    (jobState == RecordingUploadJob.STATE_MISSING_LOCAL_FILE && !file.exists())
                if (!safeToRemove) {
                    // The job changed after the candidate query, or a file given up as missing has
                    // reappeared. Never delete it merely because it looked eligible a moment ago.
                    segmentDao.recoverDeletionClaims()
                    continue
                }
                if (file.exists() && !file.delete()) {
                    segmentDao.recoverDeletionClaims()
                    continue
                }
                if (segmentDao.deleteClaimed(segment.segmentId) > 0) {
                    uploadDao.deleteForSegment(segment.segmentId)
                    totalBytes = (totalBytes - segment.sizeBytes).coerceAtLeast(0L)
                    deletedCount++
                    madeProgress = true
                }
                if (deletedCount >= MAX_DELETIONS_PER_RUN) break
            }
            if (!madeProgress) break
        }

        // Rolling buffer: overwrite footage that no detection protects.
        val rolling = RollingRetention()
        val detectionTimes = eventDao.detectionTimesSince(now - ROLLING_LOOKBACK_MS)
        var rollingDeleted = 0
        for (segment in segmentDao.retentionCandidates(EXISTING_RETENTION_SCAN_LIMIT)) {
            if (rolling.keep(segment.startedAtEpochMs, segment.endedAtEpochMs, detectionTimes, now)) continue
            // Never reclaim a segment Edge has not received: that copy is the only one.
            if (!segment.uploaded) continue
            if (segmentDao.claimForDeletion(segment.segmentId) == 0) continue
            val file = File(segment.localPath)
            if (file.exists() && !file.delete()) {
                segmentDao.recoverDeletionClaims()
                continue
            }
            if (segmentDao.deleteClaimed(segment.segmentId) > 0) {
                uploadDao.deleteForSegment(segment.segmentId)
                rollingDeleted++
            }
        }

        // Events: only those confirmed delivered to Edge, and only once they are old enough that
        // the device no longer needs to show them.
        val eventCutoff = now - EVENT_RETENTION_MS
        val deletedEvents = eventDao.deleteSyncedBefore(eventCutoff)

        // Event windows describe which recordings an event pinned; the recordings are gone, so
        // the windows are dead weight, and the join table must not outlive them.
        val deletedWindows = recordingEventDao.deleteWindowsBefore(eventCutoff)
        val deletedLinks = recordingEventDao.deleteOrphanLinks()

        // Finished upload rows: the segment they describe is long gone, so the row is dead weight.
        val deletedJobs = uploadDao.deleteCompletedBefore(now - UPLOAD_JOB_RETENTION_MS)

        // Files the database never knew about would otherwise stay forever.
        val recordingDir = File(
            applicationContext.getExternalFilesDir(Environment.DIRECTORY_MOVIES)
                ?: applicationContext.filesDir,
            RECORDING_SUBDIRECTORY
        )
        // Check every aged candidate's segment ID by primary-key lookup. A bounded list of
        // recent paths is not proof that an older database row is absent.
        val sweep = RecordingOrphanSweeper().sweep(
            directory = recordingDir,
            nowMs = now,
            indexedSegmentIds = segmentDao::indexedSegmentIds
        )

        RecordingRetentionScheduler.recordSweep(applicationContext)

        Result.success(
            workDataOf(
                "segments_deleted" to deletedCount,
                "rolling_deleted" to rollingDeleted,
                "events_deleted" to deletedEvents,
                "windows_deleted" to deletedWindows,
                "upload_jobs_deleted" to deletedJobs,
                "links_deleted" to deletedLinks,
                "orphans_deleted" to sweep.deleted,
                "orphan_bytes_freed" to sweep.freedBytes
            )
        )
    }

    companion object {
        const val MAX_STORAGE_BYTES = 10L * 1024L * 1024L * 1024L
        const val UNCONFIGURED_RETENTION_MS = 7L * 24L * 60L * 60L * 1000L
        /** Synced events are kept locally for a month so an operator can still review them. */
        const val EVENT_RETENTION_MS = 30L * 24L * 60L * 60L * 1000L
        const val RECORDING_SUBDIRECTORY = "Aegis"
        private const val BATCH_SIZE = 100
        private const val MAX_DELETIONS_PER_RUN = 500
        private const val PIN_RELEASE_BATCH_SIZE = 100
        private const val MAX_PIN_RELEASE_ROUNDS = 10
        private const val EXISTING_RETENTION_SCAN_LIMIT = 500
        /** Detection times this far back are still worth protecting footage for. */
        private const val ROLLING_LOOKBACK_MS = 24L * 60L * 60L * 1000L
        /** Upload rows are kept this long after completion, well past any reconciliation use. */
        private const val UPLOAD_JOB_RETENTION_MS = 7L * 24L * 60L * 60L * 1000L

        private fun workDataOf(vararg pairs: Pair<String, Any>) =
            androidx.work.workDataOf(*pairs)
    }
}
