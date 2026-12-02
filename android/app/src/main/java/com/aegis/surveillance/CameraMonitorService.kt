package com.aegis.surveillance

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleService
import com.aegis.core.database.AegisDatabaseProvider
import com.aegis.core.database.LocalEvent
import com.aegis.core.recording.FinalizedSegment
import com.aegis.core.recording.RecordingSegmentStore
import com.aegis.core.recording.SegmentedVideoRecorder
import com.aegis.core.recording.RecordingRetentionScheduler
import com.aegis.core.network.AegisRuntimeStatus
import com.aegis.core.network.DeviceSyncScheduler
import com.aegis.core.network.NasSyncScheduler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

class CameraMonitorService : LifecycleService() {
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var recordingStore: RecordingSegmentStore
    private var segmentedRecorder: SegmentedVideoRecorder? = null
    private var lastMotionEventAtMs = 0L

    override fun onCreate() {
        super.onCreate()
        recordingStore = RecordingSegmentStore(AegisDatabaseProvider.get(applicationContext))
        RecordingRetentionScheduler.schedule(applicationContext)
        NasSyncScheduler.schedulePeriodic(applicationContext)
        DeviceSyncScheduler.schedulePeriodic(applicationContext)
        DeviceSyncScheduler.enqueueHeartbeat(applicationContext)
        // Flush anything that was detected before the process was last killed.
        DeviceSyncScheduler.enqueueEventSync(applicationContext)
        createNotificationChannel()
        val notification: Notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_camera)
            .setContentTitle("Aegis monitoring")
            .setContentText("Starting camera and local H.264 recording.")
            .setOngoing(true)
            .build()
        ServiceCompat.startForeground(
            this,
            NOTIFICATION_ID,
            notification,
            ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA
        )
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)

        if (intent?.action == ACTION_MARK_EVENT) {
            val eventId = intent.getStringExtra(EXTRA_EVENT_ID)
            if (!eventId.isNullOrBlank()) {
                val eventAt = intent.getLongExtra(EXTRA_EVENT_AT_EPOCH_MS, System.currentTimeMillis())
                serviceScope.launch {
                    runCatching {
                        recordingStore.captureEvent(
                            eventId = eventId,
                            eventAtEpochMs = eventAt,
                            preRollSeconds = DEFAULT_PRE_ROLL_SECONDS,
                            postRollSeconds = DEFAULT_POST_ROLL_SECONDS
                        )
                    }.onFailure {
                        Log.e(TAG, "event_recording_pin_failed event_id=$eventId", it)
                    }
                }
            }
        }

        if (segmentedRecorder == null) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
                Log.e(TAG, "camera_permission_missing")
                stopSelf()
                return START_NOT_STICKY
            }
            segmentedRecorder = SegmentedVideoRecorder(
                context = applicationContext,
                lifecycleOwner = this,
                onSegmentFinalized = ::onSegmentFinalized,
                onError = ::onRecorderError,
                onMotionDetected = ::onMotionDetected
            ).also { it.start() }
            AegisRuntimeStatus.cameraActive = true
            AegisRuntimeStatus.recordingActive = true
            DeviceSyncScheduler.enqueueHeartbeat(applicationContext)
        }
        return START_STICKY
    }

    override fun onDestroy() {
        segmentedRecorder?.stop()
        segmentedRecorder = null
        AegisRuntimeStatus.reset()
        super.onDestroy()
    }

    override fun onBind(intent: Intent): IBinder? = super.onBind(intent)

    private fun onSegmentFinalized(segment: FinalizedSegment) {
        Log.i(
            TAG,
            "segment_finalized file=${segment.file.name} bytes=${segment.sizeBytes} " +
                "duration_ms=${segment.durationMillis} codec=${segment.videoMimeType} sha256=${segment.sha256}"
        )
        serviceScope.launch {
            runCatching { recordingStore.recordFinalized(segment) }
                .onSuccess { NasSyncScheduler.enqueue(applicationContext) }
                .onFailure {
                    Log.e(TAG, "segment_metadata_persist_failed file=${segment.file.name}", it)
                }
        }
    }

    private fun onRecorderError(message: String) {
        Log.e(TAG, message)
    }

    /**
     * Turns a motion signal into a persisted, uploadable event.
     *
     * A cooldown keeps one continuous movement from producing a stream of events, and the
     * event window pins the surrounding recording so the evidence is retained.
     */
    private fun onMotionDetected(score: Double) {
        val now = System.currentTimeMillis()
        if (now - lastMotionEventAtMs < MOTION_EVENT_COOLDOWN_MS) return
        lastMotionEventAtMs = now

        val eventId = UUID.randomUUID().toString()
        val severity = if (score >= MOTION_MEDIUM_SCORE) "medium" else "low"
        val metadata = JSONObject().apply {
            put("summary", "Camera motion above threshold")
            put("source", "camera_frame_difference")
            put("object_class", "motion")
            put("duration_seconds", MOTION_EVENT_WINDOW_MS / 1000)
        }.toString()

        serviceScope.launch {
            runCatching {
                AegisDatabaseProvider.get(applicationContext).localEventDao().upsert(
                    LocalEvent(
                        eventId = eventId,
                        eventType = "motion_detected",
                        severity = severity,
                        startedAtEpochMs = now,
                        metadataJson = metadata,
                        endedAtEpochMs = now + MOTION_EVENT_WINDOW_MS,
                        confidence = score.coerceIn(0.0, 1.0),
                        modelId = MOTION_MODEL_ID,
                        modelVersion = MOTION_MODEL_VERSION
                    )
                )
                recordingStore.captureEvent(
                    eventId = eventId,
                    eventAtEpochMs = now,
                    preRollSeconds = DEFAULT_PRE_ROLL_SECONDS,
                    postRollSeconds = DEFAULT_POST_ROLL_SECONDS
                )
                DeviceSyncScheduler.enqueueEventSync(applicationContext)
                Log.i(TAG, "motion_event_recorded event_id=$eventId score=$score severity=$severity")
            }.onFailure {
                Log.e(TAG, "motion_event_failed event_id=$eventId", it)
            }
        }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Aegis monitoring", NotificationManager.IMPORTANCE_LOW)
            )
        }
    }

    companion object {
        const val ACTION_MARK_EVENT = "com.aegis.surveillance.action.MARK_RECORDING_EVENT"
        const val EXTRA_EVENT_ID = "event_id"
        const val EXTRA_EVENT_AT_EPOCH_MS = "event_at_epoch_ms"

        private const val CHANNEL_ID = "aegis_monitoring"
        private const val NOTIFICATION_ID = 1001
        private const val DEFAULT_PRE_ROLL_SECONDS = 10
        private const val DEFAULT_POST_ROLL_SECONDS = 20
        // One event per minute at most, so a person walking past is one event, not hundreds.
        private const val MOTION_EVENT_COOLDOWN_MS = 60_000L
        private const val MOTION_EVENT_WINDOW_MS = 5_000L
        private const val MOTION_MEDIUM_SCORE = 0.18
        private const val MOTION_MODEL_ID = "camera-frame-difference"
        private const val MOTION_MODEL_VERSION = "v1"
        private const val TAG = "AegisCameraService"
    }
}
