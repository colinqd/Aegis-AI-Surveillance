package com.aegis.core.network

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import com.aegis.core.database.AegisDatabaseProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

object NasSyncScheduler {
    private const val WORK_NAME = "aegis-nas-recording-sync"
    private const val PERIODIC_WORK_NAME = "aegis-nas-recording-sync-periodic"

    fun enqueue(context: Context) {
        val request = oneTimeRequest()
        WorkManager.getInstance(context.applicationContext)
            .enqueueUniqueWork(WORK_NAME, ExistingWorkPolicy.KEEP, request)
    }

    /**
     * Explicit operator action: give permanent-looking failures another chance after the NAS,
     * credential or quota problem may have been fixed. The actual enqueue happens after the
     * database update so the worker cannot start before the jobs become due.
     */
    suspend fun retryFailedAndEnqueue(context: Context): Int = withContext(Dispatchers.IO) {
        val reset = AegisDatabaseProvider.get(context.applicationContext)
            .recordingUploadDao()
            .retryFailedJobs(System.currentTimeMillis())
        // If a batch is already running, append another attempt instead of letting KEEP discard
        // this explicit retry before the reset jobs are ever queried.
        WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
            WORK_NAME,
            ExistingWorkPolicy.APPEND_OR_REPLACE,
            oneTimeRequest()
        )
        reset
    }

    private fun oneTimeRequest() = OneTimeWorkRequestBuilder<NasRecordingSyncWorker>()
        .setBackoffCriteria(BackoffPolicy.LINEAR, 15, TimeUnit.SECONDS)
        .setConstraints(
            Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
        )
        .build()

    fun schedulePeriodic(context: Context) {
        val request = PeriodicWorkRequestBuilder<NasRecordingSyncWorker>(15, TimeUnit.MINUTES)
            .setConstraints(
                Constraints.Builder()
                    .setRequiredNetworkType(NetworkType.CONNECTED)
                    .build()
            )
            .build()
        WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
            PERIODIC_WORK_NAME,
            ExistingPeriodicWorkPolicy.KEEP,
            request
        )
    }
}
