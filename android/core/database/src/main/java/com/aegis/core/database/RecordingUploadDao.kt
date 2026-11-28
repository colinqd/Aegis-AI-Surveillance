package com.aegis.core.database

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query

@Dao
interface RecordingUploadDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun enqueue(job: RecordingUploadJob)

    @Query(
        """
        SELECT j.* FROM recording_upload_jobs AS j
        INNER JOIN recording_segments AS s ON s.segmentId = j.segmentId
        WHERE j.state IN ('WAITING_CONFIG', 'PENDING', 'RETRY')
          AND j.nextAttemptAtEpochMs <= :nowEpochMs
        ORDER BY j.createdAtEpochMs ASC
        LIMIT :limit
        """
    )
    suspend fun due(nowEpochMs: Long, limit: Int): List<RecordingUploadJob>

    @Query("UPDATE recording_upload_jobs SET state = :state, attemptCount = :attemptCount, lastError = :lastError, nextAttemptAtEpochMs = :nextAttemptAtEpochMs WHERE segmentId = :segmentId")
    suspend fun updateState(segmentId: String, state: String, attemptCount: Int, lastError: String?, nextAttemptAtEpochMs: Long)

    @Query("UPDATE recording_upload_jobs SET state = 'UPLOADED', uploadedAtEpochMs = :uploadedAtEpochMs, remotePath = :remotePath, lastError = NULL WHERE segmentId = :segmentId")
    suspend fun markUploaded(segmentId: String, uploadedAtEpochMs: Long, remotePath: String)

    @Query("UPDATE recording_upload_jobs SET state = 'RETRY', lastError = 'worker_interrupted', nextAttemptAtEpochMs = 0 WHERE state = 'UPLOADING'")
    suspend fun recoverInterruptedUploads()

    @Query("DELETE FROM recording_upload_jobs WHERE segmentId = :segmentId")
    suspend fun deleteForSegment(segmentId: String)
}
