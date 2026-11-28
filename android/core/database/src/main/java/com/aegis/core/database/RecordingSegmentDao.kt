package com.aegis.core.database

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query

@Dao
interface RecordingSegmentDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insertIfAbsent(segment: RecordingSegment)

    @Query(
        """
        SELECT * FROM recording_segments
        WHERE startedAtEpochMs < :windowEndEpochMs
          AND endedAtEpochMs > :windowStartEpochMs
        ORDER BY startedAtEpochMs
        """
    )
    suspend fun overlapping(windowStartEpochMs: Long, windowEndEpochMs: Long): List<RecordingSegment>

    @Query("UPDATE recording_segments SET state = :state WHERE segmentId = :segmentId")
    suspend fun setState(segmentId: String, state: String)

    @Query("SELECT * FROM recording_segments WHERE state = :state ORDER BY startedAtEpochMs LIMIT :limit")
    suspend fun byState(state: String, limit: Int): List<RecordingSegment>

    @Query("SELECT * FROM recording_segments ORDER BY startedAtEpochMs DESC LIMIT :limit")
    suspend fun recent(limit: Int): List<RecordingSegment>

    @Query("SELECT COALESCE(SUM(sizeBytes), 0) FROM recording_segments")
    suspend fun totalBytes(): Long

    @Query(
        """
        SELECT * FROM recording_segments AS s
        WHERE s.state != 'PINNED'
          AND s.createdAtEpochMs < :waitingConfigExpiryEpochMs
          AND NOT EXISTS (
              SELECT 1 FROM recording_upload_jobs AS j
              WHERE j.segmentId = s.segmentId
                AND j.state IN ('PENDING', 'UPLOADING', 'RETRY')
          )
        ORDER BY s.startedAtEpochMs ASC
        LIMIT :limit
        """
    )
    suspend fun deletionCandidates(waitingConfigExpiryEpochMs: Long, limit: Int): List<RecordingSegment>

    @Query("DELETE FROM recording_segments WHERE segmentId = :segmentId AND state != 'PINNED'")
    suspend fun deleteIfUnpinned(segmentId: String): Int
}
