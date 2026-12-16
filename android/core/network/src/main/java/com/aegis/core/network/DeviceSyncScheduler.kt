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
import java.util.concurrent.TimeUnit

/** Schedules device health reporting and event synchronisation. */
object DeviceSyncScheduler {
    private const val HEARTBEAT_PERIODIC = "aegis-heartbeat-periodic"
    private const val HEARTBEAT_ONE_SHOT = "aegis-heartbeat-one-shot"
    private const val EVENT_PERIODIC = "aegis-event-sync-periodic"
    private const val EVENT_ONE_SHOT = "aegis-event-sync-one-shot"

    private val networkConstraint: Constraints =
        Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    fun schedulePeriodic(context: Context) {
        val heartbeat = PeriodicWorkRequestBuilder<HeartbeatWorker>(HEARTBEAT_INTERVAL_MINUTES, TimeUnit.MINUTES)
            .setConstraints(networkConstraint)
            .build()
        val events = PeriodicWorkRequestBuilder<EventSyncWorker>(EVENT_INTERVAL_MINUTES, TimeUnit.MINUTES)
            .setConstraints(networkConstraint)
            .build()
        val workManager = WorkManager.getInstance(context.applicationContext)
        workManager.enqueueUniquePeriodicWork(HEARTBEAT_PERIODIC, ExistingPeriodicWorkPolicy.KEEP, heartbeat)
        workManager.enqueueUniquePeriodicWork(EVENT_PERIODIC, ExistingPeriodicWorkPolicy.KEEP, events)
    }

    fun enqueueHeartbeat(context: Context) {
        val request = OneTimeWorkRequestBuilder<HeartbeatWorker>()
            .setConstraints(networkConstraint)
            .setBackoffCriteria(BackoffPolicy.LINEAR, 15, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context.applicationContext)
            .enqueueUniqueWork(HEARTBEAT_ONE_SHOT, ExistingWorkPolicy.REPLACE, request)
    }

    fun enqueueEventSync(context: Context, append: Boolean = false) {
        val request = OneTimeWorkRequestBuilder<EventSyncWorker>()
            .setConstraints(networkConstraint)
            .setBackoffCriteria(BackoffPolicy.LINEAR, 15, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
            EVENT_ONE_SHOT,
            if (append) ExistingWorkPolicy.APPEND_OR_REPLACE else ExistingWorkPolicy.KEEP,
            request
        )
    }

    // WorkManager requires at least 15 minutes for periodic work.
    private const val HEARTBEAT_INTERVAL_MINUTES = 15L
    private const val EVENT_INTERVAL_MINUTES = 15L
}
