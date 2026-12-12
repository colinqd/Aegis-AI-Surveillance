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
     * Local paths of indexed segments, so an orphan sweep can tell a stray file from a real one.
     *
     * Only paths are read rather than whole rows: the sweep runs on a device with thousands of
     * segments and needs nothing else.
     */
    @Query("SELECT localPath FROM recording_segments ORDER BY startedAtEpochMs DESC LIMIT :limit")
    suspend fun knownLocalPaths(limit: Int): List<String>

    /**
     * Segments the rolling buffer may overwrite, with whether Edge already has each one.
     *
     * A segment with no upload job has never been queued, and one whose job is still pending or
     * failed has not arrived yet; both are excluded because the local copy is the only copy.
     * Pinned segments are excluded separately in SQL, not by the caller.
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
          AND NOT EXISTS (
              SELECT 1 FROM recording_upload_jobs AS j
              WHERE j.segmentId = s.segmentId
                AND j.state IN ('PENDING', 'UPLOADING', 'RETRY', 'FAILED')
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
          AND NOT EXISTS (
              SELECT 1 FROM recording_upload_jobs AS j
              WHERE j.segmentId = :segmentId
                AND j.state IN ('PENDING', 'UPLOADING', 'RETRY', 'FAILED')
          )
        """
    )
    suspend fun claimForDeletion(segmentId: String): Int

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
