package com.aegis.core.recording

import kotlin.math.abs

/**
 * Detects visual change by comparing a downsampled luminance grid between frames.
 *
 * This is deliberately a small deterministic detector, not a learned model: it answers the
 * narrow question "did this scene visibly change" and reports a normalised score. Event
 * policy (cooldown, severity, recording protection) belongs to the caller.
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
    fun analyze(luma: ByteArray, width: Int, height: Int, rowStride: Int, pixelStride: Int): Double? {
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
        for (index in current.indices) {
            total += abs(current[index] - baseline[index])
        }
        return total / current.size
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
