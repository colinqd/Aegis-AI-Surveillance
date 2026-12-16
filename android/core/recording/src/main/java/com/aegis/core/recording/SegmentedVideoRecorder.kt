package com.aegis.core.recording

import android.annotation.SuppressLint
import android.content.Context
import android.media.MediaExtractor
import android.media.MediaFormat
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.video.FallbackStrategy
import androidx.camera.video.FileOutputOptions
import androidx.camera.video.Quality
import androidx.camera.video.QualitySelector
import androidx.camera.video.Recorder
import androidx.camera.video.VideoCapture
import androidx.camera.video.VideoRecordEvent
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import java.io.File
import java.io.FileInputStream
import java.security.MessageDigest
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.UUID

data class FinalizedSegment(
    val file: File,
    val startedAtEpochMs: Long,
    val endedAtEpochMs: Long,
    val durationMillis: Long,
    val sizeBytes: Long,
    val sha256: String,
    val videoMimeType: String
)

/**
 * Owns a CameraX video use case and rolls H.264 MP4 files at the configured segment interval.
 *
 * Audio is intentionally disabled in this first implementation. The recorder writes only to the
 * app-specific Movies/Aegis directory; it does not upload or expose recordings to other apps.
 */
class SegmentedVideoRecorder(
    context: Context,
    private val lifecycleOwner: LifecycleOwner,
    private val policy: RecordingPolicy = RecordingPolicy(),
    private val onSegmentFinalized: (FinalizedSegment) -> Unit,
    private val onError: (String, Boolean) -> Unit,
    private val onCameraReady: () -> Unit = {},
    private val onRecordingStarting: () -> Unit = {},
    private val onRecordingStarted: () -> Unit = {},
    /** Receives a normalised motion score when the analysis stream sees visible change. */
    private val onMotionReading: ((MotionReading) -> Unit)? = null,
    /** Runs on analysed frames, throttled; null disables AI inference entirely. */
    private val objectDetector: AegisObjectDetector? = null,
    /** Receives the detections of a sampled frame. */
    private val onObjectDetected: ((List<ObjectDetection>) -> Unit)? = null
) {
    private val appContext = context.applicationContext
    private val mainHandler = Handler(Looper.getMainLooper())
    private val mainExecutor = ContextCompat.getMainExecutor(appContext)
    private val ioExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    // Analysis runs on its own thread so frame differencing can never delay segment hashing.
    private val analysisExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val motionAnalyzer = MotionAnalyzer()
    private var lastDetectionAtMs = 0L
    private var lastDetectionSeenAtMs = 0L
    private val cadence = DetectionCadence()
    private val detectionTracker = DetectionTracker()
    private val stopping = AtomicBoolean(false)

    private var cameraProvider: ProcessCameraProvider? = null
    private var videoCapture: VideoCapture<Recorder>? = null
    private var activeRecording: androidx.camera.video.Recording? = null
    private var rolloverTask: Runnable? = null
    private var storageCheckTask: Runnable? = null
    private var waitingForStorage = false
    private val storageGuard = RecordingStorageGuard()
    private var segmentStartedAtMs = 0L
    private var started = false

    fun start() {
        if (started || stopping.get()) return
        started = true
        val providerFuture = ProcessCameraProvider.getInstance(appContext)
        providerFuture.addListener({
            if (stopping.get()) return@addListener
            try {
                val provider = providerFuture.get()
                cameraProvider = provider
                val recorder = Recorder.Builder()
                    .setQualitySelector(
                        QualitySelector.from(
                            Quality.FHD,
                            FallbackStrategy.lowerQualityOrHigherThan(Quality.SD)
                        )
                    )
                    // Apply the configured target; otherwise CameraX selects its own default.
                    .setTargetVideoEncodingBitRate(policy.targetBitrate)
                    .build()
                val capture = VideoCapture.withOutput(recorder)
                // The analysis stream is only bound when a consumer wants motion signals.
                // KEEP_ONLY_LATEST keeps detection at the newest frame instead of queueing.
                val analysis = if (onMotionReading != null || objectDetector != null) {
                    ImageAnalysis.Builder()
                        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .build()
                        .also { it.setAnalyzer(analysisExecutor) { image -> analyzeFrame(image) } }
                } else {
                    null
                }
                provider.unbindAll()
                bindCamera(provider, capture, analysis)
                videoCapture = capture
                onCameraReady()
                startNextSegment()
                scheduleStorageChecks()
            } catch (error: Exception) {
                reportError(
                    "camera_bind_failed: ${error.message ?: error.javaClass.simpleName}",
                    cameraFailure = true,
                    retry = true
                )
            }
        }, mainExecutor)
    }

    @SuppressLint("MissingPermission")
    private fun bindCamera(
        provider: ProcessCameraProvider,
        capture: VideoCapture<Recorder>,
        analysis: ImageAnalysis?
    ) {
        if (analysis == null) {
            provider.bindToLifecycle(
                lifecycleOwner,
                CameraSelector.DEFAULT_BACK_CAMERA,
                capture
            )
        } else {
            provider.bindToLifecycle(
                lifecycleOwner,
                CameraSelector.DEFAULT_BACK_CAMERA,
                capture,
                analysis
            )
        }
    }

    /**
     * Downsamples the luma plane and reports a motion score.
     *
     * Any failure here is swallowed on purpose: motion detection is a best-effort signal and
     * must never interrupt recording.
     */
    /**
     * Runs object detection on a sampled frame.
     *
     * Inference is far more expensive than frame differencing, so it is throttled and shares
     * the analysis executor: a slow pass drops frames rather than delaying recording. Failures
     * are swallowed for the same reason the motion path swallows them — analysis must never
     * interrupt recording.
     */
    private fun runDetection(image: ImageProxy) {
        val detector = objectDetector ?: return
        val callback = onObjectDetected ?: return
        val now = SystemClock.elapsedRealtime()
        // Adaptive cadence: fast while something is being followed, slow in an empty scene. A fixed
        // 500 ms was both too slow to catch a subject crossing the frame and too expensive to run
        // against nothing.
        val tracking = objectDetector != null && detectionTracker.current() != null
        if (lastDetectionAtMs != 0L &&
            !cadence.isDue(now, lastDetectionAtMs, lastDetectionSeenAtMs, tracking)
        ) {
            return
        }
        lastDetectionAtMs = now
        try {
            val startedAt = SystemClock.elapsedRealtime()
            val detections = detector.detect(image.toBitmap())
            val elapsed = SystemClock.elapsedRealtime() - startedAt
            if (detections.isNotEmpty()) lastDetectionSeenAtMs = SystemClock.elapsedRealtime()
            // Inference is the most expensive thing the phone does, and there was no record of how
            // long it takes on the real camera path - only on the debug hook. Logged so a benchmark
            // can measure the distribution instead of a single sample.
            Log.d(
                TAG_DETECTION,
                "detection_timing elapsed_ms=" + elapsed + " count=" + detections.size
            )
            mainHandler.post { callback(detections) }
        } catch (error: Exception) {
            // Analysis must never interrupt recording, so this is caught rather than propagated.
            // It is still logged: a detector that fails every frame would otherwise look exactly
            // like a scene with nothing in it.
            Log.w(TAG_DETECTION, "detection_failed " + error.javaClass.simpleName, error)
        }
    }

    private fun analyzeFrame(image: ImageProxy) {
        try {
            val plane = image.planes.firstOrNull() ?: return
            val buffer = plane.buffer
            val bytes = ByteArray(buffer.remaining())
            buffer.get(bytes)
            val reading = motionAnalyzer.analyzeRegion(
                bytes, image.width, image.height, plane.rowStride, plane.pixelStride
            )
            if (reading != null && reading.score >= MotionAnalyzer.MOTION_THRESHOLD) {
                mainHandler.post { onMotionReading?.invoke(reading) }
            }
            runDetection(image)
        } catch (error: Exception) {
            // Deliberately ignored; see the method contract.
        } finally {
            image.close()
        }
    }

    fun stop() {
        if (!stopping.compareAndSet(false, true)) return
        rolloverTask?.let(mainHandler::removeCallbacks)
        rolloverTask = null
        storageCheckTask?.let(mainHandler::removeCallbacks)
        storageCheckTask = null
        val recording = activeRecording
        activeRecording = null
        recording?.stop()
        videoCapture?.let { cameraProvider?.unbind(it) }
        videoCapture = null
        cameraProvider = null
        motionAnalyzer.reset()
        analysisExecutor.shutdown()
        if (recording == null) ioExecutor.shutdown()
    }

    private fun startNextSegment() {
        if (stopping.get()) return
        val capture = videoCapture ?: return
        val directory = File(
            appContext.getExternalFilesDir(Environment.DIRECTORY_MOVIES) ?: appContext.filesDir,
            "Aegis"
        )
        if (!directory.exists() && !directory.mkdirs()) {
            reportError("recording_directory_unavailable", cameraFailure = false, retry = true)
            return
        }

        val availableBytes = storageGuard.availableBytes(directory)
        if (!storageGuard.canResume(availableBytes)) {
            waitingForStorage = true
            reportError(
                "recording_paused_low_storage available_bytes=$availableBytes",
                cameraFailure = false
            )
            rolloverTask?.let(mainHandler::removeCallbacks)
            rolloverTask = Runnable { startNextSegment() }.also {
                mainHandler.postDelayed(it, STORAGE_RETRY_DELAY_MS)
            }
            return
        }
        waitingForStorage = false
        onRecordingStarting()
        val segmentId = UUID.randomUUID().toString()
        val file = File(directory, "$segmentId.mp4")
        val output = FileOutputOptions.Builder(file).build()
        segmentStartedAtMs = System.currentTimeMillis()

        try {
            activeRecording = capture.output
                .prepareRecording(appContext, output)
                .start(mainExecutor) { event ->
                    if (event is VideoRecordEvent.Start) {
                        onRecordingStarted()
                        return@start
                    }
                    if (event !is VideoRecordEvent.Finalize) return@start
                    activeRecording = null
                    rolloverTask = null
                    if (event.hasError()) {
                        file.delete()
                        reportError(
                            "recording_finalize_error_${event.error}",
                            cameraFailure = false
                        )
                        if (stopping.get()) ioExecutor.shutdown()
                        else mainHandler.postDelayed({ startNextSegment() }, RETRY_DELAY_MS)
                    } else {
                        finalizeSegment(file)
                        if (stopping.get()) ioExecutor.shutdown()
                        else startNextSegment()
                    }
                }

            val task = Runnable {
                if (!stopping.get()) activeRecording?.stop()
            }
            rolloverTask = task
            mainHandler.postDelayed(task, policy.segmentSeconds * 1000L)
        } catch (error: Exception) {
            file.delete()
            activeRecording = null
            reportError(
                "recording_start_failed: ${error.message ?: error.javaClass.simpleName}",
                cameraFailure = false,
                retry = true
            )
        }
    }

    private fun scheduleStorageChecks() {
        storageCheckTask?.let(mainHandler::removeCallbacks)
        val task = object : Runnable {
            override fun run() {
                if (stopping.get()) return
                val directory = File(
                    appContext.getExternalFilesDir(Environment.DIRECTORY_MOVIES) ?: appContext.filesDir,
                    "Aegis"
                )
                val available = storageGuard.availableBytes(directory)
                if (activeRecording != null && storageGuard.shouldStop(available)) {
                    waitingForStorage = true
                    reportError(
                        "recording_stopped_low_storage available_bytes=$available",
                        cameraFailure = false
                    )
                    activeRecording?.stop()
                } else if (activeRecording == null && waitingForStorage && storageGuard.canResume(available)) {
                    rolloverTask?.let(mainHandler::removeCallbacks)
                    rolloverTask = null
                    waitingForStorage = false
                    startNextSegment()
                }
                mainHandler.postDelayed(this, STORAGE_CHECK_INTERVAL_MS)
            }
        }
        storageCheckTask = task
        mainHandler.postDelayed(task, STORAGE_CHECK_INTERVAL_MS)
    }

    private fun finalizeSegment(file: File) {
        // Capture the active segment bounds before the next segment can overwrite the field.
        val startedAt = segmentStartedAtMs
        val endedAt = System.currentTimeMillis()
        val duration = (endedAt - startedAt).coerceAtLeast(0L)
        ioExecutor.execute {
            try {
                val digest = MessageDigest.getInstance("SHA-256")
                FileInputStream(file).use { input ->
                    val buffer = ByteArray(BUFFER_SIZE)
                    while (true) {
                        val count = input.read(buffer)
                        if (count < 0) break
                        digest.update(buffer, 0, count)
                    }
                }
                val sha256 = digest.digest().joinToString("") { byte ->
                    (byte.toInt() and 0xff).toString(16).padStart(2, '0')
                }
                val videoMimeType = findVideoMimeType(file)
                if (videoMimeType != "video/avc") {
                    file.delete()
                    throw IllegalStateException("unsupported_video_codec:$videoMimeType")
                }
                val segment = FinalizedSegment(
                    file = file,
                    startedAtEpochMs = startedAt,
                    endedAtEpochMs = endedAt,
                    durationMillis = duration,
                    sizeBytes = file.length(),
                    sha256 = sha256,
                    videoMimeType = videoMimeType
                )
                // The final active segment must still be indexed when the service is stopping.
                mainHandler.post { onSegmentFinalized(segment) }
            } catch (error: Exception) {
                mainHandler.post {
                    reportError(
                        "segment_hash_failed: ${error.message ?: error.javaClass.simpleName}",
                        cameraFailure = false
                    )
                }
            }
        }
    }

    private fun findVideoMimeType(file: File): String {
        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(file.absolutePath)
            for (index in 0 until extractor.trackCount) {
                val mime = extractor.getTrackFormat(index).getString(MediaFormat.KEY_MIME) ?: continue
                if (mime.startsWith("video/")) return mime
            }
            throw IllegalStateException("video_track_missing")
        } finally {
            extractor.release()
        }
    }

    private fun reportError(
        message: String,
        cameraFailure: Boolean,
        retry: Boolean = false
    ) {
        mainHandler.post {
            if (stopping.get()) return@post
            onError(message, cameraFailure)
            if (retry && started) {
                mainHandler.postDelayed({
                    if (stopping.get()) return@postDelayed
                    if (videoCapture == null) {
                        // Recreate the whole CameraX use case after a provider/bind failure.
                        started = false
                        start()
                    } else if (activeRecording == null) {
                        startNextSegment()
                    }
                }, RETRY_DELAY_MS)
            }
        }
    }

    private companion object {
        const val TAG_DETECTION = "AegisDetection"
        const val BUFFER_SIZE = 64 * 1024
        const val RETRY_DELAY_MS = 5_000L
        const val STORAGE_CHECK_INTERVAL_MS = 10_000L
        const val STORAGE_RETRY_DELAY_MS = 30_000L

    }
}
