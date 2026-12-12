package com.aegis.core.recording

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import com.aegis.core.database.AegisDatabaseProvider
import kotlinx.coroutines.runBlocking
import java.util.concurrent.TimeUnit

/**
 * Schedules retention.
 *
 * The sweep is driven by storage pressure rather than a fixed six-hour clock. A camera writing
 * roughly 2 GB an hour into a 10 GB budget overflows in under six hours, so a six-hourly timer
 * would arrive after the disk was already full; conversely an idle device needs no sweeping at all.
 *
 * The periodic worker therefore runs often and cheaply - it reads one number and returns - while
 * the expensive work only happens when [RetentionPressure] says it is needed. A daily sweep is
 * still enforced as a safety net so old footage ages out even with no new recordings.
 */
object RecordingRetentionScheduler {
    private const val WORK_NAME = "aegis-recording-retention"
    private const val ONE_SHOT_NAME = "aegis-recording-retention-once"

    /** Frequent enough that pressure is noticed long before the budget is actually full. */
    private const val CHECK_INTERVAL_MINUTES = 30L

    private const val LAST_SWEEP_KEY = "aegis.retention.last_sweep_at"

    fun schedule(context: Context) {
        // Do not require STORAGE_NOT_LOW: this worker exists to recover space when storage is low.
        val request = PeriodicWorkRequestBuilder<RecordingRetentionWorker>(
            CHECK_INTERVAL_MINUTES, TimeUnit.MINUTES
        ).setConstraints(Constraints.NONE).build()
        WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
            WORK_NAME,
            ExistingPeriodicWorkPolicy.UPDATE,
            request
        )
    }

    /** Runs retention once, immediately, regardless of pressure. */
    fun runOnce(context: Context) {
        val request = OneTimeWorkRequestBuilder<RecordingRetentionWorker>().build()
        WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
            ONE_SHOT_NAME,
            ExistingWorkPolicy.REPLACE,
            request
        )
    }

    /**
     * Whether this check should do the expensive work.
     *
     * Kept here rather than in the worker so the decision is testable without a device: the worker
     * supplies the measurements, this supplies the policy.
     */
    fun shouldSweepNow(context: Context, usedBytes: Long, budgetBytes: Long): Boolean {
        val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val last = prefs.getLong(LAST_SWEEP_KEY, 0L)
        val since = System.currentTimeMillis() - last
        return RetentionPressure().shouldSweep(usedBytes, budgetBytes, since)
    }

    fun recordSweep(context: Context) {
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit().putLong(LAST_SWEEP_KEY, System.currentTimeMillis()).apply()
    }

    private const val PREFS = "aegis_retention"

    /** Convenience for callers that only have a context. */
    fun currentUsage(context: Context): Pair<Long, Long> = runBlocking {
        val dao = AegisDatabaseProvider.get(context.applicationContext).recordingSegmentDao()
        dao.totalBytes() to RecordingRetentionWorker.MAX_STORAGE_BYTES
    }
}