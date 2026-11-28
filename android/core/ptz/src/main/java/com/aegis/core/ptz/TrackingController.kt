package com.aegis.core.ptz

import kotlin.math.abs

data class PtzTarget(val panDegrees: Float, val tiltDegrees: Float)

class TrackingController(
    private val panMin: Float = 8f,
    private val panMax: Float = 172f,
    private val tiltMin: Float = 35f,
    private val tiltMax: Float = 145f,
    private val panGain: Float = 18f,
    private val tiltGain: Float = 14f,
    private val deadband: Float = 0.06f
) {
    fun nextTarget(
        currentPan: Float,
        currentTilt: Float,
        normalizedCenterX: Float,
        normalizedCenterY: Float
    ): PtzTarget {
        require(normalizedCenterX in 0f..1f && normalizedCenterY in 0f..1f)
        val errorX = normalizedCenterX - 0.5f
        val errorY = normalizedCenterY - 0.5f
        val panDelta = if (abs(errorX) < deadband) 0f else errorX * panGain
        val tiltDelta = if (abs(errorY) < deadband) 0f else errorY * tiltGain
        return PtzTarget(
            panDegrees = (currentPan + panDelta).coerceIn(panMin, panMax),
            tiltDegrees = (currentTilt - tiltDelta).coerceIn(tiltMin, tiltMax)
        )
    }
}
