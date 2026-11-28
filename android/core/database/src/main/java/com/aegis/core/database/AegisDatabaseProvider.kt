package com.aegis.core.database

import android.content.Context
import androidx.room.Room
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase

object AegisDatabaseProvider {
    @Volatile
    private var instance: AegisDatabase? = null

    fun get(context: Context): AegisDatabase =
        instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(
                context.applicationContext,
                AegisDatabase::class.java,
                "aegis-local.db"
            )
                .addMigrations(MIGRATION_1_2)
                .build()
                .also { instance = it }
        }

    private val MIGRATION_1_2 = object : Migration(1, 2) {
        override fun migrate(db: SupportSQLiteDatabase) {
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS recording_segments (
                    segmentId TEXT NOT NULL PRIMARY KEY,
                    localPath TEXT NOT NULL,
                    startedAtEpochMs INTEGER NOT NULL,
                    endedAtEpochMs INTEGER NOT NULL,
                    durationMillis INTEGER NOT NULL,
                    sizeBytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    codecMime TEXT NOT NULL,
                    state TEXT NOT NULL,
                    createdAtEpochMs INTEGER NOT NULL
                )
                """.trimIndent()
            )
            db.execSQL("CREATE INDEX IF NOT EXISTS index_recording_segments_startedAtEpochMs_endedAtEpochMs ON recording_segments(startedAtEpochMs, endedAtEpochMs)")
            db.execSQL("CREATE INDEX IF NOT EXISTS index_recording_segments_state ON recording_segments(state)")
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS recording_event_windows (
                    eventId TEXT NOT NULL PRIMARY KEY,
                    eventAtEpochMs INTEGER NOT NULL,
                    preRollStartEpochMs INTEGER NOT NULL,
                    postRollEndEpochMs INTEGER NOT NULL,
                    createdAtEpochMs INTEGER NOT NULL
                )
                """.trimIndent()
            )
            db.execSQL("CREATE INDEX IF NOT EXISTS index_recording_event_windows_preRollStartEpochMs_postRollEndEpochMs ON recording_event_windows(preRollStartEpochMs, postRollEndEpochMs)")
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS recording_event_segments (
                    eventId TEXT NOT NULL,
                    segmentId TEXT NOT NULL,
                    linkedAtEpochMs INTEGER NOT NULL,
                    PRIMARY KEY(eventId, segmentId)
                )
                """.trimIndent()
            )
            db.execSQL("CREATE INDEX IF NOT EXISTS index_recording_event_segments_segmentId ON recording_event_segments(segmentId)")
        }
    }
}
