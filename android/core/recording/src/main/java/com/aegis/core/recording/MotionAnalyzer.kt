package com.aegis.core.recording

import kotlin.math.abs

/**
 * A frame-difference reading.
 *
 * [score] is the mean absolute luminance difference in 0..1; [centroidX] and [centroidY] are
 * the motion-weighted centre of the changed cells, normalised to 0..1 with (0.5, 0.5) at the
 * frame centre. The centroid is what a mount can steer toward; it is not an object identity.
 */
data class MotionReading(
    val score: Double,
    val centroidX: Double,
    val centroidY: Double
)

/**
 * Detects visual change by comparing a downsampled luminance grid between frames.
 *
 * This is deliberately a small deterministic detector, not a learned model: it answers the
 * narrow question "did this scene visibly change, and roughly where" and reports a normalised
 * score. Event policy (cooldown, severity, recording protection) belongs to the caller.
 *
 * The score is the mean absolute luminance difference over the grid, in the 0..1 range, so
 * it is comparable across resolutions and devices.
 */
class MotionAnalyzer(
    private val gridWidth: Int = DEFAULT_GRID_WIDTH,
    private val gridHeight: Int = DEFAULT_GRID_HEIGHT
) {
    private var previous: DoubleArray? = null

    /**
     * Samples [luma] into the grid and returns the difference against the previous frame.
     *
     * Returns null for the first frame after construction or [reset], because there is no
     * previous frame to compare against yet.
     */
    fun analyze(luma: ByteArray, width: Int, height: Int, rowStride: Int, pixelStride: Int): Double? =
        analyzeRegion(luma, width, height, rowStride, pixelStride)?.score

    /** As [analyze], but also reports where the change is, for tracking. */
    fun analyzeRegion(
        luma: ByteArray,
        width: Int,
        height: Int,
        rowStride: Int,
        pixelStride: Int
    ): MotionReading? {
        if (width <= 0 || height <= 0 || luma.isEmpty()) return null
        val current = DoubleArray(gridWidth * gridHeight)
        for (gridY in 0 until gridHeight) {
            val sourceY = gridY * height / gridHeight
            val rowStart = sourceY * rowStride
            for (gridX in 0 until gridWidth) {
                val sourceX = gridX * width / gridWidth
                val index = rowStart + sourceX * pixelStride
                if (index < 0 || index >= luma.size) return null
                current[gridY * gridWidth + gridX] = (luma[index].toInt() and 0xFF) / 255.0
            }
        }

        val baseline = previous
        previous = current
        if (baseline == null) return null

        var total = 0.0
        var weightedX = 0.0
        var weightedY = 0.0
        for (gridY in 0 until gridHeight) {
            for (gridX in 0 until gridWidth) {
                val index = gridY * gridWidth + gridX
                val delta = abs(current[index] - baseline[index])
                total += delta
                weightedX += delta * (gridX + 0.5) / gridWidth
                weightedY += delta * (gridY + 0.5) / gridHeight
            }
        }

        val score = total / current.size
        // With no change at all the centroid is meaningless; report the frame centre so a
        // caller that ignores the score cannot steer on noise.
        val centroidX = if (total > 0.0) weightedX / total else 0.5
        val centroidY = if (total > 0.0) weightedY / total else 0.5
        return MotionReading(score, centroidX, centroidY)
    }

    fun reset() {
        previous = null
    }

    companion object {
        const val DEFAULT_GRID_WIDTH = 40
        const val DEFAULT_GRID_HEIGHT = 30

        /** Score at or above which a frame counts as visible motion. */
        const val MOTION_THRESHOLD = 0.06
    }
}
