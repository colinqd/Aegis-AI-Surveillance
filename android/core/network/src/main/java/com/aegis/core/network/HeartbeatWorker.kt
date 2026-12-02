package com.aegis.core.network

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException

/**
 * Reports device health to Edge.
 *
 * The payload is built from what the device can observe locally. Nothing here is inferred:
 * a component reports "ok" only while it is actually running in this process, so an
 * unhealthy device honestly reports "unavailable" instead of a stale "ok".
 */
class HeartbeatWorker(appContext: Context, params: WorkerParameters) :
    CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val config = NasSyncConfigStore.load(applicationContext) ?: run {
            Log.i(TAG, "heartbeat_skipped reason=configuration_missing")
            return@withContext Result.success()
        }
        val health = DeviceHealthCollector.collect(applicationContext)
        val payload = JSONObject().apply {
            put("device_time", EdgeHttp.nowIso())
            health.batteryPercent?.let { put("battery_percent", it) }
            health.temperatureC?.let { put("temperature_c", it.toDouble()) }
            put("network_type", health.networkType)
            put("camera_status", health.cameraStatus)
            put("ai_status", health.aiStatus)
            put("recording_status", health.recordingStatus)
            put("ptz_status", health.ptzStatus)
        }.toString()

        val request = Request.Builder()
            .url(EdgeEndpoints.heartbeat(config.baseUrl, config.deviceId))
            .post(payload.toRequestBody(EdgeHttp.json))
            .header("Authorization", "Bearer ${config.bearerToken}")
            .header("X-Device-ID", config.deviceId)
            .build()

        try {
            EdgeHttp.client.newCall(request).execute().use { response ->
                when {
                    response.isSuccessful -> {
                        Log.i(TAG, "heartbeat_accepted network=" + health.networkType +
                            " camera=" + health.cameraStatus + " recording=" + health.recordingStatus)
                        Result.success()
                    }
                    // A rejected credential will not repair itself; stop retrying until
                    // the device is enrolled again.
                    response.code == 400 || response.code == 401 || response.code == 403 -> {
                        Log.e(TAG, "heartbeat_rejected http=" + response.code)
                        Result.failure()
                    }
                    else -> {
                        Log.w(TAG, "heartbeat_retry_scheduled http=" + response.code)
                        Result.retry()
                    }
                }
            }
        } catch (error: IOException) {
            Log.w(TAG, "heartbeat_retry_scheduled error=" + error.javaClass.simpleName)
            Result.retry()
        }
    }

    companion object {
        private const val TAG = "AegisHeartbeat"
    }
}
