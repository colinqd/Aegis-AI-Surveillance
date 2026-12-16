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
                .addMigrations(
                    AegisMigrations.MIGRATION_1_2,
                    AegisMigrations.MIGRATION_2_3,
                    AegisMigrations.MIGRATION_3_4,
                    AegisMigrations.MIGRATION_4_5
                )
                .build()
                .also { instance = it }
        }
}


/**
 * Schema migrations, kept out of the provider so tests can run them against historical
 * schemas. A migration that loses or mistypes a column destroys user data on upgrade.
 */
object AegisMigrations {
val MIGRATION_1_2 = object : Migration(1, 2) {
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

val MIGRATION_2_3 = object : Migration(2, 3) {        override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS recording_upload_jobs (
                segmentId TEXT NOT NULL PRIMARY KEY,
                state TEXT NOT NULL,
                attemptCount INTEGER NOT NULL,
                nextAttemptAtEpochMs INTEGER NOT NULL,
                lastError TEXT,
                remotePath TEXT,
                createdAtEpochMs INTEGER NOT NULL,
                uploadedAtEpochMs INTEGER
            )
            """.trimIndent()
        )
        db.execSQL("CREATE INDEX IF NOT EXISTS index_recording_upload_jobs_state_createdAtEpochMs ON recording_upload_jobs(state, createdAtEpochMs)")
        db.execSQL("CREATE INDEX IF NOT EXISTS index_recording_upload_jobs_nextAttemptAtEpochMs ON recording_upload_jobs(nextAttemptAtEpochMs)")
    }
}

val MIGRATION_3_4 = object : Migration(3, 4) {
    override fun migrate(db: SupportSQLiteDatabase) {
        // Detector fields are nullable so that existing rows stay valid.
        db.execSQL("ALTER TABLE local_events ADD COLUMN endedAtEpochMs INTEGER")
        db.execSQL("ALTER TABLE local_events ADD COLUMN confidence REAL")
        db.execSQL("ALTER TABLE local_events ADD COLUMN modelId TEXT")
        db.execSQL("ALTER TABLE local_events ADD COLUMN modelVersion TEXT")
    }
}

val MIGRATION_4_5 = object : Migration(4, 5) {
    override fun migrate(db: SupportSQLiteDatabase) {
        // Null means the relationship still needs to be reported to Edge. Existing links are
        // deliberately left null: they were created locally but never acknowledged remotely.
        db.execSQL("ALTER TABLE recording_event_segments ADD COLUMN edgeLinkedAtEpochMs INTEGER")
    }
}
}
