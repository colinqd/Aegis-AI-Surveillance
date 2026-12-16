package com.aegis.core.database

import androidx.room.Entity
import androidx.room.PrimaryKey

/**
 * Locally persisted event.
 *
 * The detector fields mirror the Edge event contract so that syncing is a direct mapping
 * rather than a guess: [eventType], [severity], [confidence], the time window and the model
 * identity all travel as typed values.
 */
@Entity(tableName = "local_events")
data class LocalEvent(
    @PrimaryKey val eventId: String,
    val eventType: String,
    val severity: String,
    val startedAtEpochMs: Long,
    val metadataJson: String,
    val syncState: String = STATE_PENDING,
    val endedAtEpochMs: Long? = null,
    val confidence: Double? = null,
    val modelId: String? = null,
    val modelVersion: String? = null
) {
    companion object {
        const val STATE_PENDING = "pending"
        const val STATE_SYNCED = "synced"
        const val STATE_FAILED = "failed"
    }
}
