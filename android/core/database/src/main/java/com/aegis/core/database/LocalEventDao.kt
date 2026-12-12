package com.aegis.core.database

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query

@Dao
interface LocalEventDao {
    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(event: LocalEvent)

    @Query("SELECT * FROM local_events WHERE syncState = 'pending' ORDER BY startedAtEpochMs LIMIT :limit")
    suspend fun pending(limit: Int): List<LocalEvent>

    @Query("UPDATE local_events SET syncState = :state WHERE eventId = :eventId")
    suspend fun setSyncState(eventId: String, state: String)

    /**
     * Deletes synced events older than [cutoffEpochMs].
     *
     * Only `synced` rows are eligible: an event that never reached Edge is the only copy of
     * that evidence, so age alone must not remove it.
     */
    @Query(
        """
        DELETE FROM local_events
        WHERE syncState = 'synced' AND startedAtEpochMs < :cutoffEpochMs
        """
    )
    suspend fun deleteSyncedBefore(cutoffEpochMs: Long): Int

    @Query("SELECT COUNT(*) FROM local_events")
    suspend fun count(): Int

    @Query("SELECT COUNT(*) FROM local_events WHERE syncState = 'pending'")
    suspend fun countPending(): Int
}
