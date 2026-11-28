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
}
