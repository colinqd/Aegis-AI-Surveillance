package com.aegis.core.database

import androidx.room.Database
import androidx.room.RoomDatabase

@Database(
    entities = [
        LocalEvent::class,
        RecordingSegment::class,
        RecordingEventWindow::class,
        RecordingEventSegment::class,
        RecordingUploadJob::class
    ],
    version = 3,
    exportSchema = false
)
abstract class AegisDatabase : RoomDatabase() {
    abstract fun localEventDao(): LocalEventDao
    abstract fun recordingSegmentDao(): RecordingSegmentDao
    abstract fun recordingEventDao(): RecordingEventDao
    abstract fun recordingUploadDao(): RecordingUploadDao
}
