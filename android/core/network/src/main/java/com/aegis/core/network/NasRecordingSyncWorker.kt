package com.aegis.core.network

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.aegis.core.database.AegisDatabaseProvider
import com.aegis.core.database.RecordingSegment
import com.aegis.core.database.RecordingUploadJob
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit

class NasRecordingSyncWorker(appContext: Context, params: WorkerParameters) :
    CoroutineWorker(appContext, params) {
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(5, TimeUnit.MINUTES)
        .readTimeout(60, TimeUnit.SECONDS)
        .callTimeout(6, TimeUnit.MINUTES)
        .build()

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val config = NasSyncConfigStore.load(applicationContext) ?: run {
            Log.w(TAG, "nas_sync_config_missing; upload_jobs_remain_waiting")
            return@withContext Result.success()
        }
        val database = AegisDatabaseProvider.get(applicationContext)
        val uploadDao = database.recordingUploadDao()
        val segmentDao = database.recordingSegmentDao()
        val now = System.currentTimeMillis()
        uploadDao.recoverInterruptedUploads(now)
        val jobs = uploadDao.due(now, BATCH_SIZE)
        Log.i(TAG, "nas_sync_batch_started due_jobs=" + jobs.size)
        var shouldRetry = false

        for (job in jobs) {
            val claimedAt = System.currentTimeMillis()
            if (uploadDao.claimForUpload(job.segmentId, claimedAt, claimedAt + UPLOAD_LEASE_MS) == 0) continue
            val segment = segmentDao.byId(job.segmentId)
            if (segment == null) {
                uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                    job.attemptCount + 1, "segment_metadata_missing", Long.MAX_VALUE)
                Log.e(TAG, "nas_upload_failed segment_id=" + job.segmentId + " reason=segment_metadata_missing")
                continue
            }
            val file = File(segment.localPath)
            if (!file.isFile) {
                // The media file is gone, so the segment can never be uploaded. Record the
                // abandonment in a terminal state that does not protect the segment from
                // retention cleanup; otherwise the orphaned row outlives its evidence forever.
                segmentDao.setState(job.segmentId, RecordingSegment.STATE_ERROR)
                uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_MISSING_LOCAL_FILE,
                    job.attemptCount + 1, "local_file_missing", Long.MAX_VALUE)
                Log.e(TAG, "nas_upload_abandoned segment_id=" + job.segmentId + " reason=local_file_missing")
                continue
            }
            if (file.length() != segment.sizeBytes) {
                // A present but truncated file is still worth keeping for diagnosis, so it
                // stays in FAILED, which does protect the segment from automatic deletion.
                segmentDao.setState(job.segmentId, RecordingSegment.STATE_ERROR)
                uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                    job.attemptCount + 1, "local_file_size_mismatch", Long.MAX_VALUE)
                Log.e(TAG, "nas_upload_failed segment_id=" + job.segmentId + " reason=local_file_size_mismatch")
                continue
            }

            val endpoint = config.baseUrl.toHttpUrl().newBuilder()
                .addPathSegment("api").addPathSegment("v1")
                .addPathSegment("sites").addPathSegment(config.siteId)
                .addPathSegment("devices").addPathSegment(config.deviceId)
                .addPathSegment("recordings").addPathSegment(job.segmentId)
                .build()
            val request = Request.Builder()
                .url(endpoint)
                .put(file.asRequestBody("video/mp4".toMediaType()))
                .header("Authorization", "Bearer ${config.bearerToken}")
                .header("X-Device-ID", config.deviceId)
                .header("Idempotency-Key", job.segmentId)
                .header("X-Content-SHA256", segment.sha256)
                .header("X-Recording-Started-At", segment.startedAtEpochMs.toString())
                .header("X-Recording-Ended-At", segment.endedAtEpochMs.toString())
                .header("X-Recording-Codec", segment.codecMime)
                .build()

            try {
                client.newCall(request).execute().use { response ->
                    when {
                        response.isSuccessful -> {
                            uploadDao.markUploaded(
                                job.segmentId, System.currentTimeMillis(), endpoint.encodedPath)
                            DeviceSyncScheduler.enqueueEventSync(applicationContext, append = true)
                            Log.i(TAG, "nas_recording_uploaded segment_id=" + job.segmentId +
                                " bytes=" + segment.sizeBytes)
                        }
                        response.code == 408 || response.code == 429 || response.code >= 500 -> {
                            scheduleRetry(uploadDao, job, "nas_http_${response.code}")
                            Log.w(TAG, "nas_upload_retry_scheduled segment_id=" + job.segmentId +
                                " http=" + response.code)
                            shouldRetry = true
                        }
                        else -> {
                            uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                                job.attemptCount + 1, "nas_http_${response.code}", Long.MAX_VALUE)
                            Log.e(TAG, "nas_upload_failed segment_id=" + job.segmentId +
                                " http=" + response.code)
                        }
                    }
                }
            } catch (error: Exception) {
                // The server can reject an upload before consuming the body and close the
                // connection, which surfaces here as a write failure instead of a readable
                // status. Ask the server what it indexed before deciding retry vs. permanent.
                when (reconcileWithServer(config, job, segment)) {
                    ReconcileOutcome.UPLOADED -> {
                        uploadDao.markUploaded(
                            job.segmentId, System.currentTimeMillis(), endpoint.encodedPath)
                        DeviceSyncScheduler.enqueueEventSync(applicationContext, append = true)
                        Log.i(TAG, "nas_recording_uploaded segment_id=" + job.segmentId +
                            " reconciled=true")
                    }
                    ReconcileOutcome.CONFLICT -> {
                        segmentDao.setState(job.segmentId, RecordingSegment.STATE_ERROR)
                        uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                            job.attemptCount + 1, "remote_digest_conflict", Long.MAX_VALUE)
                        Log.e(TAG, "nas_upload_failed segment_id=" + job.segmentId +
                            " reason=remote_digest_conflict")
                    }
                    ReconcileOutcome.UNKNOWN -> {
                        scheduleRetry(uploadDao, job, error.javaClass.simpleName)
                        Log.w(TAG, "nas_upload_retry_scheduled segment_id=" + job.segmentId +
                            " error=" + error.javaClass.simpleName)
                        shouldRetry = true
                    }
                }
            }
        }
        val moreDueJobs = uploadDao.due(System.currentTimeMillis(), 1).isNotEmpty()
        if (shouldRetry || moreDueJobs) {
            Log.i(TAG, "nas_sync_batch_deferred retry=" + shouldRetry +
                " more_due_jobs=" + moreDueJobs)
            Result.retry()
        } else {
            Log.i(TAG, "nas_sync_queue_idle")
            Result.success()
        }
    }

    /** Asks Edge what it has indexed for this segment after an interrupted HTTP exchange. */
    private fun reconcileWithServer(
        config: NasSyncConfig,
        job: RecordingUploadJob,
        segment: RecordingSegment
    ): ReconcileOutcome {
        val request = Request.Builder()
            .url(EdgeEndpoints.recording(
                config.baseUrl, config.siteId, config.deviceId, job.segmentId))
            .get()
            .header("Authorization", "Bearer ${config.bearerToken}")
            .header("X-Device-ID", config.deviceId)
            .build()
        return try {
            client.newCall(request).execute().use { response ->
                when {
                    response.code == 404 -> ReconcileOutcome.UNKNOWN
                    !response.isSuccessful -> ReconcileOutcome.UNKNOWN
                    else -> {
                        val indexedDigest = JSONObject(response.body?.string().orEmpty()).optString("sha256")
                        if (indexedDigest.equals(segment.sha256, ignoreCase = true)) {
                            ReconcileOutcome.UPLOADED
                        } else {
                            ReconcileOutcome.CONFLICT
                        }
                    }
                }
            }
        } catch (error: Exception) {
            Log.w(TAG, "nas_reconcile_unavailable segment_id=" + job.segmentId +
                " error=" + error.javaClass.simpleName)
            ReconcileOutcome.UNKNOWN
        }
    }

    private suspend fun scheduleRetry(
        dao: com.aegis.core.database.RecordingUploadDao,
        job: RecordingUploadJob,
        reason: String
    ) {
        val attempts = job.attemptCount + 1
        if (attempts >= MAX_ATTEMPTS) {
            dao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                attempts, reason, Long.MAX_VALUE)
        } else {
            dao.updateState(job.segmentId, RecordingUploadJob.STATE_RETRY,
                attempts, reason, System.currentTimeMillis() + retryDelayMs(attempts))
        }
    }

    private fun retryDelayMs(attempts: Int): Long {
        val multiplier = 1L shl (attempts - 1).coerceIn(0, 10)
        return minOf(MAX_RETRY_DELAY_MS, BASE_RETRY_DELAY_MS * multiplier)
    }

    private enum class ReconcileOutcome { UPLOADED, CONFLICT, UNKNOWN }

    companion object {
        private const val TAG = "AegisNasSync"
        private const val BATCH_SIZE = 8
        private const val MAX_ATTEMPTS = 12
        private const val UPLOAD_LEASE_MS = 10L * 60L * 1000L
        private const val BASE_RETRY_DELAY_MS = 30_000L
        private const val MAX_RETRY_DELAY_MS = 6L * 60L * 60L * 1000L
    }
}
