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
    suspend fun overlapping(
        windowStartEpochMs: Long,
        windowEndEpochMs: Long
    ): List<RecordingSegment>

    @Query("UPDATE recording_segments SET state = :state WHERE segmentId = :segmentId")
    suspend fun setState(segmentId: String, state: String)

    @Query("SELECT * FROM recording_segments WHERE state = :state ORDER BY startedAtEpochMs LIMIT :limit")
    suspend fun byState(state: String, limit: Int): List<RecordingSegment>

    @Query("SELECT * FROM recording_segments ORDER BY startedAtEpochMs DESC LIMIT :limit")
    suspend fun recent(limit: Int): List<RecordingSegment>
}
