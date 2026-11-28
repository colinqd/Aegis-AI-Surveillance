package com.aegis.core.recording

import android.content.Context
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

object RecordingRetentionScheduler {
    private const val WORK_NAME = "aegis-recording-retention"

    fun schedule(context: Context) {
        // Do not require STORAGE_NOT_LOW: this worker exists to recover space when storage is low.
        val request = PeriodicWorkRequestBuilder<RecordingRetentionWorker>(6, TimeUnit.HOURS)
            .build()
        WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
            WORK_NAME,
            ExistingPeriodicWorkPolicy.KEEP,
            request
        )
    }
}
