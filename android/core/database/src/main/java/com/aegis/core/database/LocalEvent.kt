package com.aegis.core.database

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "local_events")
data class LocalEvent(
    @PrimaryKey val eventId: String,
    val eventType: String,
    val severity: String,
    val startedAtEpochMs: Long,
    val metadataJson: String,
    val syncState: String = "pending"
)
