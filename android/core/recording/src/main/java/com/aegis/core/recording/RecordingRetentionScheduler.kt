package com.aegis.core.recording

import android.content.Context
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

object RecordingRetentionScheduler {
    private const val WORK_NAME = "aegis-recording-retention"
    private const val ONE_SHOT_NAME = "aegis-recording-retention-once"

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

    /**
     * Runs retention once, immediately.
     *
     * The periodic interval is six hours, so without this there is no way to observe the worker's
     * behaviour on a bench within a reasonable time. Exposed for testing rather than for product
     * use; the schedule above is what actually enforces retention.
     */
    fun runOnce(context: Context) {
        val request = OneTimeWorkRequestBuilder<RecordingRetentionWorker>().build()
        WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
            ONE_SHOT_NAME,
            ExistingWorkPolicy.REPLACE,
            request
        )
    }
}
