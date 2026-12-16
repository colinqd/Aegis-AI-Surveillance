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
        WHERE state != 'DELETING'
          AND startedAtEpochMs < :windowEndEpochMs
          AND endedAtEpochMs > :windowStartEpochMs
        ORDER BY startedAtEpochMs
        """
    )
    suspend fun overlapping(windowStartEpochMs: Long, windowEndEpochMs: Long): List<RecordingSegment>

    @Query("UPDATE recording_segments SET state = :state WHERE segmentId = :segmentId AND state != 'DELETING'")
    suspend fun setState(segmentId: String, state: String)

    @Query("SELECT * FROM recording_segments WHERE segmentId = :segmentId LIMIT 1")
    suspend fun byId(segmentId: String): RecordingSegment?

    @Query("SELECT * FROM recording_segments WHERE state = :state ORDER BY startedAtEpochMs LIMIT :limit")
    suspend fun byState(state: String, limit: Int): List<RecordingSegment>

    @Query("SELECT * FROM recording_segments ORDER BY startedAtEpochMs DESC LIMIT :limit")
    suspend fun recent(limit: Int): List<RecordingSegment>

    @Query("SELECT COALESCE(SUM(sizeBytes), 0) FROM recording_segments")
    suspend fun totalBytes(): Long

    /**
     * Returns the IDs among [segmentIds] that still have database rows.
     *
     * The orphan sweep must not use a recent, limited list of paths as proof that older files are
     * unknown. Lookup is by primary key and the caller batches IDs to keep the query bounded.
     * This is intentionally synchronous: the retention worker runs on Dispatchers.IO.
     */
    @Query("SELECT segmentId FROM recording_segments WHERE segmentId IN (:segmentIds)")
    fun indexedSegmentIds(segmentIds: List<String>): List<String>

    /**
     * Segments the rolling buffer may evaluate, with whether Edge already has each one.
     *
     * The caller must additionally require [RetentionCandidate.uploaded] before deleting through
     * [claimForDeletion]. Returning READY rows here lets the rolling policy inspect them without
     * weakening the upload proof required by the atomic claim.
     */
    @Query(
        """
        SELECT s.segmentId AS segmentId,
               s.localPath AS localPath,
               s.startedAtEpochMs AS startedAtEpochMs,
               s.endedAtEpochMs AS endedAtEpochMs,
               EXISTS (
                   SELECT 1 FROM recording_upload_jobs AS j
                   WHERE j.segmentId = s.segmentId
                     AND j.state = 'UPLOADED'
               ) AS uploaded
        FROM recording_segments AS s
        WHERE s.state = 'READY'
        ORDER BY s.startedAtEpochMs ASC
        LIMIT :limit
        """
    )
    suspend fun retentionCandidates(limit: Int): List<RetentionCandidate>

    @Query(
        """
        SELECT * FROM recording_segments AS s
        WHERE s.state NOT IN ('PINNED', 'DELETING')
          AND (:forceOldest = 1 OR s.createdAtEpochMs < :waitingConfigExpiryEpochMs)
          AND (
              EXISTS (
                  SELECT 1 FROM recording_upload_jobs AS j
                  WHERE j.segmentId = s.segmentId AND j.state = 'UPLOADED'
              )
              OR EXISTS (
                  SELECT 1 FROM recording_upload_jobs AS j
                  WHERE j.segmentId = s.segmentId AND j.state = 'MISSING_LOCAL_FILE'
              )
          )
        ORDER BY s.startedAtEpochMs ASC
        LIMIT :limit
        """
    )
    suspend fun deletionCandidates(
        waitingConfigExpiryEpochMs: Long,
        forceOldest: Boolean,
        limit: Int
    ): List<RecordingSegment>

    @Query(
        """
        UPDATE recording_segments SET state = 'DELETING'
        WHERE segmentId = :segmentId
          AND state NOT IN ('PINNED', 'DELETING')
          AND (
              EXISTS (
                  SELECT 1 FROM recording_upload_jobs AS j
                  WHERE j.segmentId = :segmentId AND j.state = 'UPLOADED'
              )
              OR EXISTS (
                  SELECT 1 FROM recording_upload_jobs AS j
                  WHERE j.segmentId = :segmentId AND j.state = 'MISSING_LOCAL_FILE'
              )
          )
        """
    )
    suspend fun claimForDeletion(segmentId: String): Int

    /**
     * Releases old or over-budget event pins only after the media and every local event link are
     * confirmed at Edge. [eventBeforeEpochMs] null means age is not a condition (capacity mode);
     * otherwise the newest linked event must be older than the cutoff. The UPDATE repeats the
     * safety predicate so a link inserted between candidate selection and release re-protects it.
     */
    @Query(
        """
        UPDATE recording_segments SET state = 'READY'
        WHERE state = 'PINNED'
          AND segmentId IN (
            SELECT s.segmentId FROM recording_segments AS s
            WHERE s.state = 'PINNED'
              AND EXISTS (
                  SELECT 1 FROM recording_upload_jobs AS j
                  WHERE j.segmentId = s.segmentId AND j.state = 'UPLOADED'
              )
              AND NOT EXISTS (
                  SELECT 1 FROM recording_event_segments AS l
                  LEFT JOIN local_events AS e ON e.eventId = l.eventId
                  WHERE l.segmentId = s.segmentId
                    AND (e.eventId IS NULL OR e.syncState != 'synced'
                         OR l.edgeLinkedAtEpochMs IS NULL)
              )
              AND (
                  :eventBeforeEpochMs IS NULL
                  OR COALESCE((
                      SELECT MAX(e2.startedAtEpochMs)
                      FROM recording_event_segments AS l2
                      INNER JOIN local_events AS e2 ON e2.eventId = l2.eventId
                      WHERE l2.segmentId = s.segmentId
                  ), s.startedAtEpochMs) < :eventBeforeEpochMs
              )
            ORDER BY s.startedAtEpochMs ASC
            LIMIT :limit
          )
        """
    )
    suspend fun releaseSyncedPins(eventBeforeEpochMs: Long?, limit: Int): Int

    @Query("SELECT COALESCE(SUM(sizeBytes), 0) FROM recording_segments WHERE state = 'PINNED'")
    suspend fun pinnedBytes(): Long

    @Query("UPDATE recording_segments SET state = 'READY' WHERE state = 'DELETING'")
    suspend fun recoverDeletionClaims()

    @Query("DELETE FROM recording_segments WHERE segmentId = :segmentId AND state = 'DELETING'")
    suspend fun deleteClaimed(segmentId: String): Int
}

/**
 * What the rolling buffer needs to decide whether a segment may be overwritten.
 *
 * A plain projection rather than the full row: the sweep runs over thousands of segments and
 * only needs the times and whether Edge already has a copy.
 */
data class RetentionCandidate(
    val segmentId: String,
    val localPath: String,
    val startedAtEpochMs: Long,
    val endedAtEpochMs: Long,
    val uploaded: Boolean
)
