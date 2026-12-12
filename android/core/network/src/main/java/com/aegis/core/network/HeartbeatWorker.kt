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
            // A certificate that does not match cannot start matching by itself, and retrying a
            // TLS failure forever is what turns "misconfigured" into "device silently offline"
            // with nothing in the console to explain it. Report it as a failure so the reason is
            // visible, and keep retrying network interruptions, which do clear.
            if (isCertificateFailure(error)) {
                Log.e(
                    TAG,
                    "heartbeat_failed reason=tls_trust_mismatch " +
                        "detail=" + error.javaClass.simpleName
                )
                Result.failure()
            } else {
                Log.w(TAG, "heartbeat_retry_scheduled error=" + error.javaClass.simpleName)
                Result.retry()
            }
        }
    }

    companion object {
        private const val TAG = "AegisHeartbeat"

        /**
         * Whether this failure is a trust problem rather than a transient network one.
         *
         * `SSLHandshakeException` is an `IOException`, so without this it is indistinguishable
         * from a dropped connection and gets retried indefinitely.
         */
        internal fun isCertificateFailure(error: Throwable): Boolean {
            var current: Throwable? = error
            while (current != null) {
                if (current is java.security.cert.CertificateException) return true
                if (current is javax.net.ssl.SSLHandshakeException) return true
                if (current is javax.net.ssl.SSLPeerUnverifiedException) return true
                current = current.cause
            }
            return false
        }
    }
}
