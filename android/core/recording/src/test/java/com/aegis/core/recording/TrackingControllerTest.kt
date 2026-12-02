package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class TrackingControllerTest {

    private fun reading(x: Double, y: Double, score: Double = 0.2) = MotionReading(score, x, y)

    @Test
    fun centredTargetHoldsStill() {
        val controller = TrackingController()
        assertNull(controller.nextTarget(reading(0.5, 0.5), currentPanDeg = 90f, currentTiltDeg = 90f))
    }

    @Test
    fun deadbandIgnoresSmallJitter() {
        val controller = TrackingController(deadband = 0.1)
        // 0.54 maps to an error of 0.08, inside the deadband.
        assertNull(controller.nextTarget(reading(0.54, 0.46), 90f, 90f))
    }

    @Test
    fun targetRightOfCentreIncreasesPan() {
        val controller = TrackingController(gainDegPerUnit = 60f, maxStepDeg = 100f)
        val target = controller.nextTarget(reading(0.75, 0.5), 90f, 90f)
        assertNotNull(target)
        // Error is +0.5, so the correction is 30 degrees.
        assertEquals(120f, target!!.panDeg, 0.01f)
        assertEquals(90f, target.tiltDeg, 0.01f)
    }

    @Test
    fun targetLeftOfCentreDecreasesPan() {
        val controller = TrackingController(gainDegPerUnit = 60f, maxStepDeg = 100f)
        val target = controller.nextTarget(reading(0.25, 0.5), 90f, 90f)
        assertEquals(60f, target!!.panDeg, 0.01f)
    }

    @Test
    fun targetBelowCentreIncreasesTilt() {
        val controller = TrackingController(gainDegPerUnit = 60f, maxStepDeg = 100f)
        val target = controller.nextTarget(reading(0.5, 0.75), 90f, 90f)
        assertEquals(90f, target!!.panDeg, 0.01f)
        assertEquals(120f, target.tiltDeg, 0.01f)
    }

    @Test
    fun stepIsCappedPerUpdate() {
        val controller = TrackingController(gainDegPerUnit = 200f, maxStepDeg = 8f)
        val target = controller.nextTarget(reading(1.0, 1.0), 90f, 90f)
        // Full-scale error would ask for 200 degrees; the cap limits it to the step.
        assertEquals(98f, target!!.panDeg, 0.01f)
        assertEquals(98f, target.tiltDeg, 0.01f)
    }

    @Test
    fun targetIsClampedToCalibratedTravel() {
        val controller = TrackingController(
            panRange = 8f..172f,
            tiltRange = 35f..145f,
            gainDegPerUnit = 200f,
            maxStepDeg = 40f
        )
        val high = controller.nextTarget(reading(1.0, 1.0), 170f, 140f)
        assertEquals(172f, high!!.panDeg, 0.01f)
        assertEquals(145f, high.tiltDeg, 0.01f)

        val low = controller.nextTarget(reading(0.0, 0.0), 10f, 40f)
        assertEquals(8f, low!!.panDeg, 0.01f)
        assertEquals(35f, low.tiltDeg, 0.01f)
    }

    @Test
    fun holdingAtTheLimitProducesNoCommand() {
        val controller = TrackingController(panRange = 8f..172f)
        // Already at the far end and asked to go further: nothing to send.
        assertNull(controller.nextTarget(reading(1.0, 0.5), 172f, 90f))
    }

    @Test
    fun directionCanBeInvertedForTheBuildWiring() {
        val normal = TrackingController(gainDegPerUnit = 60f, maxStepDeg = 100f)
        val inverted = TrackingController(
            gainDegPerUnit = 60f,
            maxStepDeg = 100f,
            invertPan = true,
            invertTilt = true
        )
        val target = reading(0.75, 0.75)
        assertEquals(120f, normal.nextTarget(target, 90f, 90f)!!.panDeg, 0.01f)
        assertEquals(60f, inverted.nextTarget(target, 90f, 90f)!!.panDeg, 0.01f)
    }
}
