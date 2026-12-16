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
import com.aegis.core.recording.AegisObjectDetector
import com.aegis.core.recording.DetectionPolicy
import com.aegis.core.recording.DetectionTracker
import com.aegis.core.recording.MotionReading
import com.aegis.core.recording.ObjectDetection
import com.aegis.core.recording.TrackingController
import com.aegis.core.recording.RecordingSegmentStore
import com.aegis.core.recording.SegmentedVideoRecorder
import com.aegis.core.recording.RecordingRetentionScheduler
import com.aegis.core.network.AegisRuntimeStatus
import com.aegis.core.network.DeviceSyncScheduler
import com.aegis.core.network.NasSyncScheduler
import com.aegis.core.network.NasSyncConfigStore
import com.aegis.core.network.PtzCommandClient
import com.aegis.core.network.PtzMode
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

class CameraMonitorService : LifecycleService() {
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var recordingStore: RecordingSegmentStore
    private var segmentedRecorder: SegmentedVideoRecorder? = null
    private var lastMotionEventAtMs = 0L
    private val trackingController = TrackingController()
    private var lastTrackingSendAtMs = 0L
    private var lastTrackAtMs = 0L
    private var lastReturnHomeAtMs = 0L
    private var objectDetector: AegisObjectDetector? = null
    private var lastPersonEventAtMs = 0L
    // Keeps the mount on one subject instead of re-picking the best box every frame.
    private val detectionTracker = DetectionTracker()
    // Dead-reckoned from the last command, shared with the manual controls so a manual move is
    // not invisible to tracking.
    private val trackedPanDeg: Float get() = PtzPosition.panDeg
    private val trackedTiltDeg: Float get() = PtzPosition.tiltDeg

    override fun onCreate() {
        super.onCreate()
        recordingStore = RecordingSegmentStore(AegisDatabaseProvider.get(applicationContext))
        RecordingRetentionScheduler.schedule(applicationContext)
        NasSyncScheduler.schedulePeriodic(applicationContext)
        DeviceSyncScheduler.schedulePeriodic(applicationContext)
        // A missing model leaves aiActive false; the motion path keeps working.
        objectDetector = AegisObjectDetector.create(applicationContext)
        AegisRuntimeStatus.aiActive = objectDetector != null
        AegisRuntimeStatus.markCameraStarting()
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
        startTrackingSupervisor()
    }

    /**
     * Periodically returns the mount home once tracking has been idle.
     *
     * This cannot live in the detection callback: that callback stops firing exactly when the
     * subject leaves, which is the moment the mount needs to come back.
     */
    private fun startTrackingSupervisor() {
        serviceScope.launch {
            while (true) {
                delay(TRACKING_SUPERVISOR_INTERVAL_MS)
                runCatching { maybeReturnHome(System.currentTimeMillis()) }
                    .onFailure { Log.w(TAG, "tracking_supervisor_failed", it) }
            }
        }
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

        if (BuildConfig.DEBUG && intent?.action == ACTION_DEBUG_RUN_RETENTION) {
            // Retention runs every six hours, so a bench session could not observe it otherwise.
            RecordingRetentionScheduler.runOnce(applicationContext)
        }

        if (BuildConfig.DEBUG && intent?.action == ACTION_DEBUG_INJECT_MOTION) {
            // Testability hook: a static bench scene produces no motion, so the tracking wiring
            // could never be exercised on a real device. Debug builds only; release builds and
            // the shipped manifest never expose it.
            onMotionDetected(
                MotionReading(
                    score = intent.getFloatExtra(EXTRA_DEBUG_SCORE, 0.5f).toDouble(),
                    centroidX = intent.getFloatExtra(EXTRA_DEBUG_CENTROID_X, 0.5f).toDouble(),
                    centroidY = intent.getFloatExtra(EXTRA_DEBUG_CENTROID_Y, 0.5f).toDouble()
                )
            )
        }

        if (BuildConfig.DEBUG && intent?.action == ACTION_DEBUG_DETECT_IMAGE) {
            // Testability hook: proves the detector end to end on a static bench scene, where
            // the camera never sees anything worth detecting. Debug builds only.
            val path = intent.getStringExtra(EXTRA_DEBUG_IMAGE_PATH)
            if (!path.isNullOrBlank()) {
                serviceScope.launch {
                    runCatching {
                        val bitmap = android.graphics.BitmapFactory.decodeFile(path)
                            ?: error("cannot decode image at $path")
                        val detector = objectDetector ?: error("detector unavailable")
                        val started = System.currentTimeMillis()
                        val detections = detector.detect(bitmap)
                        Log.i(
                            TAG,
                            "debug_detection path=$path count=${detections.size} " +
                                "elapsed_ms=${System.currentTimeMillis() - started} " +
                                detections.joinToString(",") {
                                    "${it.label}:${"%.3f".format(it.confidence)}"
                                }
                        )
                        onObjectDetected(detections)
                    }.onFailure { Log.e(TAG, "debug_detection_failed path=$path", it) }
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
                onCameraReady = AegisRuntimeStatus::markCameraReady,
                onRecordingStarting = AegisRuntimeStatus::markCameraStarting,
                onRecordingStarted = AegisRuntimeStatus::markRecordingStarted,
                onMotionReading = ::onMotionDetected,
                objectDetector = objectDetector,
                onObjectDetected = ::onObjectDetected
            ).also { it.start() }
            DeviceSyncScheduler.enqueueHeartbeat(applicationContext)
        }
        return START_STICKY
    }

    override fun onDestroy() {
        serviceScope.cancel()
        objectDetector?.close()
        objectDetector = null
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

    private fun onRecorderError(message: String, cameraFailure: Boolean) {
        Log.e(TAG, message)
        val lowStorage = message.startsWith("recording_paused_low_storage") ||
            message.startsWith("recording_stopped_low_storage")
        if (lowStorage) {
            AegisRuntimeStatus.markLowStorage()
        } else {
            AegisRuntimeStatus.markRecorderError(cameraFailure)
        }
        DeviceSyncScheduler.enqueueHeartbeat(applicationContext)
    }

    /**
     * Turns a motion signal into a persisted, uploadable event.
     *
     * A cooldown keeps one continuous movement from producing a stream of events, and the
     * event window pins the surrounding recording so the evidence is retained.
     */
    private fun onMotionDetected(reading: MotionReading) {
        lastTrackAtMs = System.currentTimeMillis()
        trackTarget(reading)

        val now = System.currentTimeMillis()
        if (now - lastMotionEventAtMs < MOTION_EVENT_COOLDOWN_MS) return
        lastMotionEventAtMs = now

        val score = reading.score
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

    /**
     * Steers the mount toward where the frame changed.
     *
     * The controller works from the motion centroid, not an object identity, so this follows
     * "something is moving here" rather than "this is the same person". Replacing the source
     * with a detector later means feeding the same [TrackingController], not rewriting it.
     *
     * The current angle is dead-reckoned from the last command issued, because the phone
     * cannot read the executor's state; repeated short-TTL commands let it converge.
     */
    /**
     * Turns an AI detection into an event, and optionally into a tracking target.
     *
     * This is what frame differencing cannot do: a person standing still produces almost no
     * pixel change yet still matters. Detection runs continuously, so a cooldown keeps one
     * person from producing an event every sampled frame.
     */
    private fun onObjectDetected(detections: List<ObjectDetection>) {
        // Filter to the classes the installation cares about, in preference order, and then let
        // the tracker decide which of them is *the* subject. Picking the best box per frame makes
        // the mount swap targets whenever a newcomer scores higher, which looks like tracking but
        // behaves like noise.
        val accepted = DetectionPolicy.selectAll(detections)
        val subject = detectionTracker.update(System.currentTimeMillis(), accepted) ?: return

        // An identified object is a better target than raw motion.
        if (PtzTrackingPreference.isEnabled(applicationContext)) {
            trackTarget(
                MotionReading(subject.confidence.toDouble(), subject.centreX, subject.centreY)
            )
        }

        val primary = subject

        val now = System.currentTimeMillis()
        if (now - lastPersonEventAtMs < OBJECT_EVENT_COOLDOWN_MS) return
        lastPersonEventAtMs = now

        val eventId = UUID.randomUUID().toString()
        val metadata = JSONObject().apply {
            put("summary", "Detected ${primary.label}")
            put("source", "on_device_detector")
            put("object_class", primary.label)
            put("bounding_box", JSONObject().apply {
                put("left", primary.left)
                put("top", primary.top)
                put("right", primary.right)
                put("bottom", primary.bottom)
            })
            put("duration_seconds", MOTION_EVENT_WINDOW_MS / 1000)
        }.toString()

        serviceScope.launch {
            runCatching {
                AegisDatabaseProvider.get(applicationContext).localEventDao().upsert(
                    LocalEvent(
                        eventId = eventId,
                        eventType = "${primary.label}_detected",
                        severity = "medium",
                        startedAtEpochMs = now,
                        metadataJson = metadata,
                        endedAtEpochMs = now + MOTION_EVENT_WINDOW_MS,
                        confidence = primary.confidence.coerceIn(0f, 1f).toDouble(),
                        modelId = DETECTOR_MODEL_ID,
                        modelVersion = AegisObjectDetector.MODEL_VERSION
                    )
                )
                recordingStore.captureEvent(
                    eventId = eventId,
                    eventAtEpochMs = now,
                    preRollSeconds = DEFAULT_PRE_ROLL_SECONDS,
                    postRollSeconds = DEFAULT_POST_ROLL_SECONDS
                )
                DeviceSyncScheduler.enqueueEventSync(applicationContext)
                Log.i(
                    TAG,
                    "object_event_recorded event_id=$eventId label=${primary.label} " +
                        "confidence=${primary.confidence}"
                )
            }.onFailure {
                Log.e(TAG, "object_event_failed event_id=$eventId", it)
            }
        }
    }

    /**
     * Puts the mount back where it started once tracking has nothing to follow.
     *
     * Tracking used to end by simply stopping: the mount stayed wherever the last person left it,
     * so over a week of watching the camera would drift to a wall and never recover. The return is
     * issued once, after a grace period, because a single missed frame is not "the subject left".
     */
    private fun maybeReturnHome(now: Long) {
        if (!PtzTrackingPreference.isEnabled(applicationContext)) return
        if (now - lastTrackAtMs < TRACKING_RETURN_GRACE_MS) return
        if (now - lastTrackAtMs > TRACKING_RETURN_GIVE_UP_MS) return
        if (now - lastReturnHomeAtMs < TRACKING_RETURN_COOLDOWN_MS) return
        lastReturnHomeAtMs = now
        sendTrackingCommand(PtzMode.HOME, null, null)
        PtzPosition.recordHome()
    }

    /**
     * Resets the dead-reckoned position after a manual command.
     *
     * Tracking estimates where the mount is from what it asked for. A manual move is not visible
     * to that estimate, so without this the next tracked target is computed from a stale base and
     * the mount jumps back before it starts following.
     */
    private fun syncTrackingBaseline(panDeg: Float, tiltDeg: Float) {
        PtzPosition.record(panDeg, tiltDeg)
    }

    private fun sendTrackingCommand(mode: PtzMode, panDeg: Float?, tiltDeg: Float?) {
        val config = NasSyncConfigStore.load(applicationContext) ?: return
        serviceScope.launch {
            runCatching {
                PtzCommandClient.issue(
                    config = config,
                    mode = mode,
                    panDegrees = panDeg,
                    tiltDegrees = tiltDeg,
                    validForMs = TRACKING_VALID_FOR_MS
                )
            }.onFailure { Log.w(TAG, "ptz_${mode.name.lowercase()}_failed", it) }
        }
    }

    private fun sendCommandToMount(mode: PtzMode) {
        if (mode == PtzMode.HOME) syncTrackingBaseline(PtzPosition.HOME_PAN_DEG, PtzPosition.HOME_TILT_DEG)
        sendTrackingCommand(mode, null, null)
    }

    private fun trackTarget(reading: MotionReading) {
        if (!PtzTrackingPreference.isEnabled(applicationContext)) return
        val now = System.currentTimeMillis()
        if (now - lastTrackingSendAtMs < TRACKING_SEND_INTERVAL_MS) return
        val config = NasSyncConfigStore.load(applicationContext) ?: return
        val target = trackingController.nextTarget(reading, trackedPanDeg, trackedTiltDeg) ?: return

        lastTrackingSendAtMs = now
        lastTrackAtMs = now
        PtzPosition.record(target.panDeg, target.tiltDeg)
        serviceScope.launch {
            runCatching {
                PtzCommandClient.issue(
                    config = config,
                    mode = PtzMode.TRACK,
                    panDegrees = target.panDeg,
                    tiltDegrees = target.tiltDeg,
                    validForMs = TRACKING_VALID_FOR_MS
                )
            }.onFailure { Log.w(TAG, "tracking_command_failed", it) }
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
        /** Debug-only: injects a synthetic motion reading to exercise the tracking wiring. */
        const val ACTION_DEBUG_INJECT_MOTION = "com.aegis.surveillance.action.DEBUG_INJECT_MOTION"
        const val EXTRA_DEBUG_CENTROID_X = "debug_centroid_x"
        const val EXTRA_DEBUG_CENTROID_Y = "debug_centroid_y"
        const val EXTRA_DEBUG_SCORE = "debug_score"
        /** Debug-only: runs the detector on an image file and logs the result. */
        const val ACTION_DEBUG_DETECT_IMAGE = "com.aegis.surveillance.action.DEBUG_DETECT_IMAGE"
        const val EXTRA_DEBUG_IMAGE_PATH = "debug_image_path"
        /** Debug-only: runs the retention worker once so its effect can be observed on a bench. */
        const val ACTION_DEBUG_RUN_RETENTION = "com.aegis.surveillance.action.DEBUG_RUN_RETENTION"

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
        private const val DETECTOR_MODEL_ID = "efficientdet-lite0"
        // Detection samples continuously, so one person would otherwise become one event per
        // sampled frame (about two per second).
        private const val OBJECT_EVENT_COOLDOWN_MS = 60_000L
        // Tracking updates are frequent but short-lived: the executor drops a target after the
        // TTL, so a controller that stops sending also stops the mount.
        private const val TRACKING_SEND_INTERVAL_MS = 350L
        private const val TRACKING_VALID_FOR_MS = 700
        /** A brief gap between detections is not "the subject left". */
        private const val TRACKING_RETURN_GRACE_MS = 30_000L
        /** Beyond this the mount stays put: coming home hours later would be a surprise. */
        private const val TRACKING_RETURN_GIVE_UP_MS = 10L * 60L * 1000L
        private const val TRACKING_RETURN_COOLDOWN_MS = 60_000L
        private const val TRACKING_SUPERVISOR_INTERVAL_MS = 10_000L
        private const val TAG = "AegisCameraService"
    }
}
