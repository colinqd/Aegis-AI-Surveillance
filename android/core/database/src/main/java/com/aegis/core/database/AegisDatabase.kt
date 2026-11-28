package com.aegis.core.database

import androidx.room.Database
import androidx.room.RoomDatabase

@Database(entities = [LocalEvent::class], version = 1, exportSchema = false)
abstract class AegisDatabase : RoomDatabase() {
    abstract fun localEventDao(): LocalEventDao
}
