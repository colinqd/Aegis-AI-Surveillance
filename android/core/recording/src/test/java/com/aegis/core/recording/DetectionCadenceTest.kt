package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DetectionCadenceTest {

    private val cadence = DetectionCadence(
        activeIntervalMs = 250,
        idleIntervalMs = 1_000,
        activeForMs = 30_000
    )

    @Test
    fun anEmptySceneSamplesSlowly() {
        // No detection has ever been seen: this is the battery-saving case.
        assertEquals(1_000, cadence.intervalFor(nowMs = 10_000, lastDetectionMs = 0, tracking = false))
    }

    @Test
    fun trackingSamplesFast() {
        assertEquals(250, cadence.intervalFor(nowMs = 10_000, lastDetectionMs = 10_000, tracking = true))
    }

    @Test
    fun staysFastForAWhileAfterASighting() {
        // A subject that walked out of frame usually comes back; dropping to idle immediately makes
        // the mount and the recorder miss the return.
        assertEquals(
            250,
            cadence.intervalFor(nowMs = 10_000, lastDetectionMs = 9_000, tracking = false)
        )
    }

    @Test
    fun returnsToIdleOnceTheSightingIsOld() {
        assertEquals(
            1_000,
            cadence.intervalFor(nowMs = 60_000, lastDetectionMs = 10_000, tracking = false)
        )
    }

    @Test
    fun isDueRespectsTheCurrentInterval() {
        val now = 10_000L
        // Empty scene: a sample 300 ms later is not due yet.
        assertFalse(cadence.isDue(now, lastRunMs = now - 300, lastDetectionMs = 0, tracking = false))
        assertTrue(cadence.isDue(now, lastRunMs = now - 1_100, lastDetectionMs = 0, tracking = false))
        // Tracking: 300 ms is already past the fast interval.
        assertTrue(cadence.isDue(now, lastRunMs = now - 300, lastDetectionMs = now, tracking = true))
    }

    @Test
    fun theIdleCadenceStillCatchesAnArrivalWithinAboutASecond() {
        // The slow end must not be so slow that someone walking in is missed entirely.
        assertTrue(cadence.idleIntervalMs <= 1_500)
    }

    @Test
    fun rejectsAnIdleCadenceFasterThanTheActiveOne() {
        try {
            DetectionCadence(activeIntervalMs = 500, idleIntervalMs = 100)
            org.junit.Assert.fail("expected an incoherent cadence to be rejected")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message!!.contains("idle cadence"))
        }
    }
}