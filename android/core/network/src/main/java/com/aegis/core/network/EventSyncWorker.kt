package com.aegis.core.network

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.aegis.core.database.AegisDatabaseProvider
import com.aegis.core.database.LocalEvent
import com.aegis.core.database.RecordingEventSegment
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.time.Instant

/**
 * Pushes locally detected events to Edge.
 *
 * Idempotency is carried by the local event id: a retry after an ambiguous failure can be
 * replayed safely, and Edge returns the original event instead of creating a duplicate.
 * Events rejected with a permanent status are marked failed locally so they stop consuming
 * the queue, while transient failures leave them pending.
 */
class EventSyncWorker(appContext: Context, params: WorkerParameters) :
    CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val config = NasSyncConfigStore.load(applicationContext) ?: run {
            Log.i(TAG, "event_sync_skipped reason=configuration_missing")
            return@withContext Result.success()
        }
        val database = AegisDatabaseProvider.get(applicationContext)
        val dao = database.localEventDao()
        val events = dao.pending(BATCH_SIZE)

        var shouldRetry = false
        for (event in events) {
            when (post(config, event)) {
                Outcome.ACCEPTED -> {
                    dao.setSyncState(event.eventId, LocalEvent.STATE_SYNCED)
                    Log.i(TAG, "event_synced event_id=" + event.eventId + " type=" + event.eventType)
                }
                Outcome.REJECTED -> {
                    dao.setSyncState(event.eventId, LocalEvent.STATE_FAILED)
                    Log.e(TAG, "event_rejected event_id=" + event.eventId)
                }
                Outcome.RETRY -> {
                    shouldRetry = true
                    Log.w(TAG, "event_retry_pending event_id=" + event.eventId)
                }
            }
        }

        val links = database.recordingEventDao().pendingEdgeLinks(LINK_BATCH_SIZE)
        val linksByEvent = links.groupBy { it.eventId }
        for ((eventId, eventLinks) in linksByEvent) {
            when (linkRecordings(config, eventId, eventLinks.map { it.segmentId })) {
                Outcome.ACCEPTED -> {
                    database.recordingEventDao().markEdgeLinked(
                        eventId, eventLinks.map { it.segmentId }, System.currentTimeMillis()
                    )
                    Log.i(TAG, "event_recording_links_synced event_id=$eventId count=${eventLinks.size}")
                }
                Outcome.REJECTED -> {
                    // Keep the links unacknowledged. A transient Edge inconsistency or a segment
                    // still settling should not be marked complete; the periodic worker retries.
                    shouldRetry = true
                    Log.e(TAG, "event_recording_links_rejected event_id=$eventId count=${eventLinks.size}")
                }
                Outcome.RETRY -> {
                    shouldRetry = true
                    Log.w(TAG, "event_recording_links_retry event_id=$eventId count=${eventLinks.size}")
                }
            }
        }

        if (events.isEmpty() && links.isEmpty()) {
            Log.i(TAG, "event_sync_queue_idle")
        }
        if (shouldRetry) Result.retry() else Result.success()
    }

    private fun post(config: NasSyncConfig, event: LocalEvent): Outcome {
        val metadata = try {
            JSONObject(event.metadataJson.ifBlank { "{}" })
        } catch (error: Exception) {
            Log.e(TAG, "event_metadata_invalid event_id=" + event.eventId)
            return Outcome.REJECTED
        }
        val payload = JSONObject().apply {
            put("event_id", event.eventId)
            put("event_type", event.eventType)
            put("severity", event.severity)
            event.confidence?.let { put("confidence", it) }
            put("started_at", Instant.ofEpochMilli(event.startedAtEpochMs).toString())
            event.endedAtEpochMs?.let { put("ended_at", Instant.ofEpochMilli(it).toString()) }
            event.modelId?.let { put("model_id", it) }
            event.modelVersion?.let { put("model_version", it) }
            put("metadata", metadata)
        }.toString()

        val request = Request.Builder()
            .url(EdgeEndpoints.events(config.baseUrl))
            .post(payload.toRequestBody(EdgeHttp.json))
            .header("Authorization", "Bearer ${config.bearerToken}")
            .header("X-Device-ID", config.deviceId)
            .header("Idempotency-Key", event.eventId)
            .build()

        return try {
            EdgeHttp.client.newCall(request).execute().use { response ->
                when {
                    response.isSuccessful -> Outcome.ACCEPTED
                    response.code == 408 || response.code == 429 || response.code >= 500 ->
                        Outcome.RETRY
                    else -> Outcome.REJECTED
                }
            }
        } catch (error: IOException) {
            Outcome.RETRY
        }
    }

    private fun linkRecordings(
        config: NasSyncConfig,
        eventId: String,
        segmentIds: List<String>
    ): Outcome {
        val payload = JSONObject().apply {
            put("segment_ids", org.json.JSONArray(segmentIds))
        }.toString()
        val request = Request.Builder()
            .url(EdgeEndpoints.eventRecordings(config.baseUrl, eventId))
            .post(payload.toRequestBody(EdgeHttp.json))
            .header("Authorization", "Bearer ${config.bearerToken}")
            .header("X-Device-ID", config.deviceId)
            .build()
        return try {
            EdgeHttp.client.newCall(request).execute().use { response ->
                when {
                    response.isSuccessful -> Outcome.ACCEPTED
                    response.code == 408 || response.code == 429 || response.code >= 500 -> Outcome.RETRY
                    // 404 can mean the event/segment has not settled at Edge yet, but also a
                    // permanently wrong scope. Keep it retryable until explicit reconciliation.
                    response.code == 404 || response.code == 409 -> Outcome.RETRY
                    else -> Outcome.REJECTED
                }
            }
        } catch (error: IOException) {
            Outcome.RETRY
        }
    }

    private enum class Outcome { ACCEPTED, REJECTED, RETRY }

    companion object {
        private const val TAG = "AegisEventSync"
        private const val BATCH_SIZE = 20
        private const val LINK_BATCH_SIZE = 200
    }
}
