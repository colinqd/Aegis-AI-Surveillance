package com.aegis.core.recording

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.aegis.core.database.AegisDatabaseProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/** Enforces a soft local quota without deleting pinned or undelivered recordings. */
class RecordingRetentionWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val database = AegisDatabaseProvider.get(applicationContext)
        val segmentDao = database.recordingSegmentDao()
        val uploadDao = database.recordingUploadDao()
        segmentDao.recoverDeletionClaims()
        val expiry = System.currentTimeMillis() - UNCONFIGURED_RETENTION_MS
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
                val file = File(segment.localPath)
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
        Result.success()
    }

    companion object {
        const val MAX_STORAGE_BYTES = 10L * 1024L * 1024L * 1024L
        const val UNCONFIGURED_RETENTION_MS = 7L * 24L * 60L * 60L * 1000L
        private const val BATCH_SIZE = 100
        private const val MAX_DELETIONS_PER_RUN = 500
    }
}
