package com.aegis.core.database

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query

@Dao
interface RecordingUploadDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun enqueue(job: RecordingUploadJob)

    @Query("""
        SELECT j.* FROM recording_upload_jobs AS j
        INNER JOIN recording_segments AS s ON s.segmentId = j.segmentId
        WHERE j.state IN ('WAITING_CONFIG', 'PENDING', 'RETRY')
          AND j.nextAttemptAtEpochMs <= :nowEpochMs
        ORDER BY j.createdAtEpochMs ASC
        LIMIT :limit
    """)
    suspend fun due(nowEpochMs: Long, limit: Int): List<RecordingUploadJob>

    @Query("UPDATE recording_upload_jobs SET state = 'RETRY', lastError = 'worker_interrupted', nextAttemptAtEpochMs = 0 WHERE state = 'UPLOADING' AND nextAttemptAtEpochMs <= :nowEpochMs")
    suspend fun recoverInterruptedUploads(nowEpochMs: Long)

    @Query("UPDATE recording_upload_jobs SET state = 'UPLOADING', nextAttemptAtEpochMs = :leaseUntilEpochMs WHERE segmentId = :segmentId AND state IN ('WAITING_CONFIG', 'PENDING', 'RETRY') AND nextAttemptAtEpochMs <= :nowEpochMs")
    suspend fun claimForUpload(segmentId: String, nowEpochMs: Long, leaseUntilEpochMs: Long): Int

    @Query("UPDATE recording_upload_jobs SET state = :state, attemptCount = :attemptCount, lastError = :lastError, nextAttemptAtEpochMs = :nextAttemptAtEpochMs WHERE segmentId = :segmentId")
    suspend fun updateState(segmentId: String, state: String, attemptCount: Int, lastError: String?, nextAttemptAtEpochMs: Long)

    @Query("UPDATE recording_upload_jobs SET state = 'UPLOADED', uploadedAtEpochMs = :uploadedAtEpochMs, remotePath = :remotePath, lastError = NULL, nextAttemptAtEpochMs = 9223372036854775807 WHERE segmentId = :segmentId")
    suspend fun markUploaded(segmentId: String, uploadedAtEpochMs: Long, remotePath: String)

    @Query("SELECT state FROM recording_upload_jobs WHERE segmentId = :segmentId")
    suspend fun stateForSegment(segmentId: String): String?

    /**
     * Makes recoverable permanent failures eligible for another attempt after the operator has
     * fixed the server, credential or quota cause. MISSING_LOCAL_FILE is deliberately excluded:
     * retrying cannot recreate a file that is no longer on the device.
     */
    @Query("""
        UPDATE recording_upload_jobs
        SET state = 'PENDING', attemptCount = 0, nextAttemptAtEpochMs = :nowEpochMs, lastError = NULL
        WHERE state = 'FAILED'
    """)
    suspend fun retryFailedJobs(nowEpochMs: Long): Int

    @Query("DELETE FROM recording_upload_jobs WHERE segmentId = :segmentId")
    suspend fun deleteForSegment(segmentId: String)

    /**
     * Removes finished job rows.
     *
     * A completed upload keeps its row so the buffer can tell "Edge has this" from "it does not",
     * but nothing pruned those rows and none of them carries information once its segment is long
     * gone. Without this the table grows for the life of the installation.
     *
     * Only orphaned terminal rows are removed. While the segment row still exists, its UPLOADED
     * job is the proof that local file deletion is safe; deleting that proof early would make the
     * segment permanently non-collectable. The retention worker deletes both rows together.
     */
    @Query(
        """
        DELETE FROM recording_upload_jobs
        WHERE state = 'UPLOADED'
          AND uploadedAtEpochMs IS NOT NULL
          AND uploadedAtEpochMs < :cutoffEpochMs
          AND NOT EXISTS (
              SELECT 1 FROM recording_segments AS s WHERE s.segmentId = recording_upload_jobs.segmentId
          )
        """
    )
    suspend fun deleteCompletedBefore(cutoffEpochMs: Long): Int

    /**
     * Segments for which this device still has the only copy. A missing job row is treated as
     * local-only as well: the safe default for identity migration is to block, not to assume
     * that an unqueued file reached Edge.
     */
    @Query(
        """
        SELECT COUNT(*) FROM recording_segments AS s
        WHERE s.state != 'DELETING'
          AND NOT EXISTS (
              SELECT 1 FROM recording_upload_jobs AS j
              WHERE j.segmentId = s.segmentId
                AND j.state IN ('UPLOADED', 'MISSING_LOCAL_FILE')
          )
        """
    )
    suspend fun countLocalOnlySegments(): Int

    @Query("SELECT COUNT(*) FROM recording_upload_jobs")
    suspend fun count(): Int
}
