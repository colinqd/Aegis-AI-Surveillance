package com.aegis.core.network

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.aegis.core.database.AegisDatabaseProvider
import com.aegis.core.database.RecordingUploadJob
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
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
        val config = NasSyncConfigStore.load(applicationContext) ?: return@withContext Result.success()
        val database = AegisDatabaseProvider.get(applicationContext)
        val uploadDao = database.recordingUploadDao()
        val segmentDao = database.recordingSegmentDao()
        val now = System.currentTimeMillis()
        uploadDao.recoverInterruptedUploads(now)
        val jobs = uploadDao.due(now, BATCH_SIZE)
        var shouldRetry = false

        for (job in jobs) {
            val claimedAt = System.currentTimeMillis()
            if (uploadDao.claimForUpload(job.segmentId, claimedAt, claimedAt + UPLOAD_LEASE_MS) == 0) continue
            val segment = segmentDao.byId(job.segmentId)
            if (segment == null) {
                uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                    job.attemptCount + 1, "segment_metadata_missing", Long.MAX_VALUE)
                continue
            }
            val file = File(segment.localPath)
            if (!file.isFile || file.length() != segment.sizeBytes) {
                uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                    job.attemptCount + 1, "local_file_missing_or_size_mismatch", Long.MAX_VALUE)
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
                        response.isSuccessful -> uploadDao.markUploaded(
                            job.segmentId, System.currentTimeMillis(), endpoint.encodedPath)
                        response.code == 408 || response.code == 429 || response.code >= 500 -> {
                            scheduleRetry(uploadDao, job, "nas_http_${response.code}")
                            shouldRetry = true
                        }
                        else -> uploadDao.updateState(job.segmentId, RecordingUploadJob.STATE_FAILED,
                            job.attemptCount + 1, "nas_http_${response.code}", Long.MAX_VALUE)
                    }
                }
            } catch (error: Exception) {
                scheduleRetry(uploadDao, job, error.javaClass.simpleName)
                shouldRetry = true
            }
        }
        if (shouldRetry) Result.retry() else Result.success()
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

    private fun retryDelayMs(attempts: Int): Long {\n        val multiplier = 1L shl (attempts - 1).coerceIn(0, 10)\n        return minOf(MAX_RETRY_DELAY_MS, BASE_RETRY_DELAY_MS * multiplier)\n    }\n\n    companion object {
        private const val BATCH_SIZE = 8
        private const val MAX_ATTEMPTS = 12
        private const val UPLOAD_LEASE_MS = 10L * 60L * 1000L
        private const val BASE_RETRY_DELAY_MS = 30_000L
        private const val MAX_RETRY_DELAY_MS = 6L * 60L * 60L * 1000L
    }
}
