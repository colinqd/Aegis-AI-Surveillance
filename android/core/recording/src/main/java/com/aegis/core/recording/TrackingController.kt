package com.aegis.core.recording

import kotlin.math.abs

/** A concrete pan/tilt pair, in degrees, to send to the mount. */
data class PtzTarget(val panDeg: Float, val tiltDeg: Float)

/**
 * Turns "where the target is in the frame" into "how far to move the mount".
 *
 * Kept as pure arithmetic so the control law is unit-tested independently of the camera, the
 * network and the hardware. Three properties matter more than tracking quality:
 *
 *  - a deadband, so a jittery centroid does not make the mount hunt around the centre;
 *  - a per-update step cap, so a wildly wrong centroid cannot command a large jump;
 *  - hard clamping to the calibrated travel range.
 *
 * The executor still applies its own slew limit and deadman. This class decides only where to
 * aim next; it is not a safety boundary.
 *
 * Servo orientation differs per build, so direction is configurable rather than assumed. If
 * the mount moves the wrong way when the target is to the right, flip [invertPan].
 */
class TrackingController(
    private val panRange: ClosedFloatingPointRange<Float> = 8f..172f,
    private val tiltRange: ClosedFloatingPointRange<Float> = 35f..145f,
    private val deadband: Double = DEFAULT_DEADBAND,
    private val gainDegPerUnit: Float = DEFAULT_GAIN_DEG_PER_UNIT,
    private val maxStepDeg: Float = DEFAULT_MAX_STEP_DEG,
    private val invertPan: Boolean = false,
    private val invertTilt: Boolean = false
) {

    /**
     * Returns the next target, or null when the mount should hold still.
     *
     * Null means either the error is inside the deadband or clamping left the target
     * unchanged; sending either would be wasted traffic.
     */
    fun nextTarget(reading: MotionReading, currentPanDeg: Float, currentTiltDeg: Float): PtzTarget? {
        val errorX = signedError(reading.centroidX, invertPan)
        val errorY = signedError(reading.centroidY, invertTilt)
        if (abs(errorX) < deadband && abs(errorY) < deadband) return null

        val pan = clamp(currentPanDeg + step(errorX), panRange)
        val tilt = clamp(currentTiltDeg + step(errorY), tiltRange)
        if (pan == currentPanDeg && tilt == currentTiltDeg) return null
        return PtzTarget(pan, tilt)
    }

    /** Maps a 0..1 frame coordinate to -1..1 where 0 is centred. */
    private fun signedError(coordinate: Double, invert: Boolean): Double {
        val centred = ((coordinate - 0.5) * 2.0).coerceIn(-1.0, 1.0)
        return if (invert) -centred else centred
    }

    private fun step(error: Double): Float =
        (error * gainDegPerUnit).toFloat().coerceIn(-maxStepDeg, maxStepDeg)

    private fun clamp(value: Float, range: ClosedFloatingPointRange<Float>): Float =
        value.coerceIn(range.start, range.endInclusive)

    companion object {
        const val DEFAULT_DEADBAND = 0.08
        const val DEFAULT_GAIN_DEG_PER_UNIT = 60f
        const val DEFAULT_MAX_STEP_DEG = 8f

        /**
         * Motion score below which a frame must not steer the mount.
         *
         * Reuses the event threshold so "an event was recorded" and "the mount follows" cannot
         * disagree about what counts as motion.
         */
        const val TRACKABLE_SCORE = MotionAnalyzer.MOTION_THRESHOLD
    }
}
