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

    /**
     * Unacknowledged links whose event and segment have both reached the states needed by Edge.
     * A missing upload row or a non-uploaded job simply keeps the link pending; no timestamp or
     * failure marker is written, so a later upload automatically makes it eligible.
     */
    @Query(
        """
        SELECT l.* FROM recording_event_segments AS l
        INNER JOIN local_events AS e ON e.eventId = l.eventId
        INNER JOIN recording_segments AS s ON s.segmentId = l.segmentId
        INNER JOIN recording_upload_jobs AS j ON j.segmentId = l.segmentId
        WHERE l.edgeLinkedAtEpochMs IS NULL
          AND e.syncState = 'synced'
          AND j.state = 'UPLOADED'
        ORDER BY l.linkedAtEpochMs ASC
        LIMIT :limit
        """
    )
    suspend fun pendingEdgeLinks(limit: Int): List<RecordingEventSegment>

    @Query(
        """
        UPDATE recording_event_segments
        SET edgeLinkedAtEpochMs = :nowEpochMs
        WHERE eventId = :eventId AND segmentId IN (:segmentIds)
        """
    )
    suspend fun markEdgeLinked(eventId: String, segmentIds: List<String>, nowEpochMs: Long): Int

    /**
     * Drops event windows older than [cutoffEpochMs].
     *
     * A window only describes which recordings an event pinned. Once those recordings have been
     * deleted the window is meaningful to nobody, and nothing else prunes this table, so on a
     * 24/7 device it would otherwise grow forever.
     */
    @Query("DELETE FROM recording_event_windows WHERE eventAtEpochMs < :cutoffEpochMs")
    suspend fun deleteWindowsBefore(cutoffEpochMs: Long): Int

    /** Removes links whose window no longer exists, so the join table cannot drift. */
    @Query(
        """
        DELETE FROM recording_event_segments
        WHERE eventId NOT IN (SELECT eventId FROM recording_event_windows)
        """
    )
    suspend fun deleteOrphanLinks(): Int

    @Query(
        """
        SELECT COUNT(*) FROM recording_event_segments
        WHERE edgeLinkedAtEpochMs IS NULL
        """
    )
    suspend fun countUnconfirmedEdgeLinks(): Int

    @Query("SELECT COUNT(*) FROM recording_event_windows")
    suspend fun countWindows(): Int
}
