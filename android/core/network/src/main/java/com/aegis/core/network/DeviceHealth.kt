package com.aegis.core.network

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager

/**
 * Runtime state published by the monitoring service so that heartbeats report what the
 * device is actually doing instead of a static placeholder.
 *
 * A status is deliberately conservative: it only reports "ok" when the corresponding
 * component is running in this process.
 */
object AegisRuntimeStatus {
    const val CAMERA_STARTING = "starting"
    const val CAMERA_OK = "ok"
    const val CAMERA_ERROR = "error"
    const val RECORDING_STARTING = "starting"
    const val RECORDING_OK = "ok"
    const val RECORDING_LOW_STORAGE = "low_storage"
    const val RECORDING_ERROR = "error"
    const val RECORDING_IDLE = "idle"

    @Volatile
    var cameraState: String = CAMERA_STARTING
        private set

    @Volatile
    var recordingState: String = RECORDING_IDLE
        private set

    @Volatile
    var aiActive: Boolean = false

    @Volatile
    var ptzActive: Boolean = false

    fun markCameraStarting() {
        cameraState = CAMERA_STARTING
        recordingState = RECORDING_STARTING
    }

    fun markCameraReady() {
        cameraState = CAMERA_OK
    }

    fun markRecordingStarted() {
        cameraState = CAMERA_OK
        recordingState = RECORDING_OK
    }

    fun markLowStorage() {
        recordingState = RECORDING_LOW_STORAGE
    }

    fun markRecorderError(cameraFailure: Boolean) {
        if (cameraFailure) cameraState = CAMERA_ERROR
        recordingState = RECORDING_ERROR
    }

    fun cameraStatus(): String = cameraState

    fun recordingStatus(): String = recordingState

    fun aiStatus(): String = if (aiActive) "ok" else "disabled"

    // "bound" is reported once a command has actually been accepted by Edge, so a device
    // that has never driven a mount does not claim it can.
    fun ptzStatus(): String = if (ptzActive) "ok" else "not_available"

    fun reset() {
        cameraState = CAMERA_STARTING
        recordingState = RECORDING_IDLE
        aiActive = false
        ptzActive = false
    }
}

/** Snapshot of device health as reported by the heartbeat contract. */
data class DeviceHealth(
    val batteryPercent: Int?,
    val temperatureC: Float?,
    val networkType: String,
    val cameraStatus: String,
    val aiStatus: String,
    val recordingStatus: String,
    val ptzStatus: String,
)

object DeviceHealthCollector {
    fun collect(context: Context): DeviceHealth {
        val battery = context.registerReceiver(
            null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)
        )
        val level = battery?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = battery?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val percent = if (level >= 0 && scale > 0) level * 100 / scale else null

        // EXTRA_TEMPERATURE is tenths of a degree Celsius.
        val tenths = battery?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Int.MIN_VALUE)
            ?: Int.MIN_VALUE
        val temperature = if (tenths != Int.MIN_VALUE) tenths / 10f else null

        return DeviceHealth(
            batteryPercent = percent,
            temperatureC = temperature,
            networkType = networkType(context),
            cameraStatus = AegisRuntimeStatus.cameraStatus(),
            aiStatus = AegisRuntimeStatus.aiStatus(),
            recordingStatus = AegisRuntimeStatus.recordingStatus(),
            ptzStatus = AegisRuntimeStatus.ptzStatus(),
        )
    }

    fun networkType(context: Context): String {
        val manager = context.getSystemService(ConnectivityManager::class.java)
            ?: return "unknown"
        val network = manager.activeNetwork ?: return "offline"
        val capabilities = manager.getNetworkCapabilities(network) ?: return "unknown"
        return when {
            capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
            capabilities.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "cellular"
            capabilities.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            else -> "unknown"
        }
    }
}
