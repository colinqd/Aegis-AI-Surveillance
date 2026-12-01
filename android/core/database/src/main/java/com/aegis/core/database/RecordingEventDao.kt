package com.aegis.core.database

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query

@Dao
interface RecordingEventDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insertWindow(window: RecordingEventWindow)

    @Query(
        """
        SELECT * FROM recording_event_windows
        WHERE preRollStartEpochMs < :segmentEndEpochMs
          AND postRollEndEpochMs > :segmentStartEpochMs
        ORDER BY eventAtEpochMs
        """
    )
    suspend fun windowsOverlappingSegment(
        segmentStartEpochMs: Long,
        segmentEndEpochMs: Long
    ): List<RecordingEventWindow>

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insertLinks(links: List<RecordingEventSegment>)

    @Query("SELECT * FROM recording_event_segments WHERE eventId = :eventId")
    suspend fun linksForEvent(eventId: String): List<RecordingEventSegment>
}
