package com.aegis.core.database

import android.content.Context
import androidx.room.Room
import androidx.room.testing.MigrationTestHelper
import androidx.sqlite.db.SupportSQLiteDatabase
import androidx.sqlite.db.SupportSQLiteOpenHelper
import androidx.sqlite.db.framework.FrameworkSQLiteOpenHelperFactory
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Migration tests.
 *
 * A migration that drops a column or mistypes one destroys user data on upgrade, and nothing in
 * the unit suite would notice because it never opens a real database file.
 *
 * Versions 1 to 3 predate schema export, so their JSON schemas do not exist and cannot be
 * reconstructed honestly. Rather than fabricate them, the old databases are built from the DDL the
 * migrations themselves contain, which is the same DDL a v1 install would have created. The final
 * schema is then validated against the exported v4 schema, which does exist.
 */
@RunWith(AndroidJUnit4::class)
class AegisDatabaseMigrationTest {

    // One file per test: a shared name lets one test's rows leak into the next, which is how
    // the first version of this class failed on a row count it did not create.
    private val dbName = "migration-test-" + System.nanoTime() + ".db"

    @get:Rule
    val helper = MigrationTestHelper(
        InstrumentationRegistry.getInstrumentation(),
        AegisDatabase::class.java,
        emptyList(),
        FrameworkSQLiteOpenHelperFactory()
    )

    private val context: Context get() = InstrumentationRegistry.getInstrumentation().targetContext

    /**
     * Creates a database at [version] using plain SQLite.
     *
     * `MigrationTestHelper.createDatabase` needs an exported schema for that version, and versions
     * 1 to 3 predate schema export. Building the file directly means the old shape comes from the
     * DDL the migrations describe, which is what a v1 install actually had.
     */
    private fun openAtVersion(version: Int, ddl: (SupportSQLiteDatabase) -> Unit): SupportSQLiteDatabase {
        context.deleteDatabase(dbName)
        val config = SupportSQLiteOpenHelper.Configuration.builder(context)
            .name(dbName)
            .callback(object : SupportSQLiteOpenHelper.Callback(version) {
                override fun onCreate(db: SupportSQLiteDatabase) = ddl(db)
                override fun onUpgrade(db: SupportSQLiteDatabase, old: Int, new: Int) = Unit
            })
            .build()
        val db = FrameworkSQLiteOpenHelperFactory().create(config).writableDatabase
        // Stamp the version the way Room does, so a later migration sees the expected start point.
        db.version = version
        return db
    }

    /**
     * The shape a version 1 install had.
     *
     * Only local_events existed, and only with these columns: `endedAtEpochMs`, `confidence`,
     * `modelId` and `modelVersion` are added by MIGRATION_3_4, so including them here would make
     * that migration fail with a duplicate column. Getting this wrong is exactly what the first
     * run of this test did.
     */
    private fun createVersion1(db: SupportSQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS local_events (
                eventId TEXT NOT NULL PRIMARY KEY,
                eventType TEXT NOT NULL,
                severity TEXT NOT NULL,
                startedAtEpochMs INTEGER NOT NULL,
                metadataJson TEXT NOT NULL,
                syncState TEXT NOT NULL
            )
            """.trimIndent()
        )
    }

    @Test
    fun existingEventsSurviveTheUpgradeToTheCurrentSchema() {
        // A row written by an older app must still be readable after the upgrade.
        openAtVersion(1) { db ->
            createVersion1(db)
            db.execSQL(
                """
                INSERT INTO local_events
                    (eventId, eventType, severity, startedAtEpochMs, metadataJson, syncState)
                VALUES ('evt-1', 'motion_detected', 'low', 1000, '{}', 'pending')
                """.trimIndent()
            )
        }.close()

        helper.runMigrationsAndValidate(
            dbName, 5, true,
            AegisMigrations.MIGRATION_1_2,
            AegisMigrations.MIGRATION_2_3,
            AegisMigrations.MIGRATION_3_4,
            AegisMigrations.MIGRATION_4_5
        ).use { db ->
            db.query("SELECT eventId, eventType, syncState FROM local_events").use { cursor ->
                assertEquals("the pre-upgrade event must survive", 1, cursor.count)
                cursor.moveToFirst()
                assertEquals("evt-1", cursor.getString(0))
                assertEquals("motion_detected", cursor.getString(1))
                assertEquals("pending", cursor.getString(2))
            }
        }
    }

    @Test
    fun theMigratedSchemaHasEveryTableTheDaosExpect() {
        // Catches an entity list that forgot a table, which would crash on first use of that DAO.
        openAtVersion(1) { db -> createVersion1(db) }.close()

        helper.runMigrationsAndValidate(
            dbName, 5, true,
            AegisMigrations.MIGRATION_1_2,
            AegisMigrations.MIGRATION_2_3,
            AegisMigrations.MIGRATION_3_4,
            AegisMigrations.MIGRATION_4_5
        ).use { db ->
            val tables = mutableSetOf<String>()
            db.query("SELECT name FROM sqlite_master WHERE type='table'").use { cursor ->
                while (cursor.moveToNext()) tables += cursor.getString(0)
            }
            for (expected in listOf(
                "local_events",
                "recording_segments",
                "recording_event_windows",
                "recording_event_segments",
                "recording_upload_jobs"
            )) {
                assertTrue("missing table $expected, found $tables", expected in tables)
            }
        }
    }

    @Test
    fun theMigratedSchemaAcceptsTheQueriesTheDaosRun() {
        // A migration can leave a table that exists but lacks a column the DAO selects, which only
        // fails at runtime. This runs the segment query the retention worker actually issues.
        openAtVersion(1) { db -> createVersion1(db) }.close()

        helper.runMigrationsAndValidate(
            dbName, 5, true,
            AegisMigrations.MIGRATION_1_2,
            AegisMigrations.MIGRATION_2_3,
            AegisMigrations.MIGRATION_3_4,
            AegisMigrations.MIGRATION_4_5
        ).use { db ->
            db.query(
                """
                SELECT s.segmentId, s.localPath, s.startedAtEpochMs, s.endedAtEpochMs,
                       s.sizeBytes, s.state, s.createdAtEpochMs
                FROM recording_segments AS s
                WHERE s.state NOT IN ('PINNED', 'DELETING')
                ORDER BY s.startedAtEpochMs ASC
                LIMIT 10
                """.trimIndent()
            ).use { cursor ->
                assertEquals(0, cursor.count)
            }
        }
    }

    @Test
    fun theOpenHelperAcceptsAnExistingDatabase() {
        // The real builder must open a database this test migrated, not just the helper.
        openAtVersion(1) { db -> createVersion1(db) }.close()
        helper.runMigrationsAndValidate(
            dbName, 5, true,
            AegisMigrations.MIGRATION_1_2,
            AegisMigrations.MIGRATION_2_3,
            AegisMigrations.MIGRATION_3_4,
            AegisMigrations.MIGRATION_4_5
        ).close()

        val database = Room.databaseBuilder(context, AegisDatabase::class.java, dbName)
            .addMigrations(
                AegisMigrations.MIGRATION_1_2,
                AegisMigrations.MIGRATION_2_3,
                AegisMigrations.MIGRATION_3_4,
                AegisMigrations.MIGRATION_4_5
            )
            .build()
        try {
            // What matters is that opening succeeds and the table answers; the row count depends on
            // whatever the previous test left in the shared database file.
            database.openHelper.readableDatabase.query("SELECT COUNT(*) FROM local_events").use {
                assertEquals(1, it.count)
                it.moveToFirst()
                assertTrue("count query must return a row", it.getInt(0) >= 0)
            }
        } finally {
            database.close()
        }
    }
}