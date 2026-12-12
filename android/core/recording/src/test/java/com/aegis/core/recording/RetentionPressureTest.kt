package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RetentionPressureTest {

    private val pressure = RetentionPressure(
        highWaterMark = 0.80,
        lowWaterMark = 0.65,
        maxAgeMs = 24L * 60L * 60L * 1000L
    )
    private val budget = 10L * 1024 * 1024 * 1024  // 10 GiB
    private val hour = 60L * 60L * 1000L

    @Test
    fun quietDeviceWithRoomDoesNotSweep() {
        // A camera that has recorded little has nothing to reclaim, whatever the clock says.
        assertFalse(pressure.shouldSweep(usedBytes = budget / 4, budgetBytes = budget, msSinceLastSweep = hour))
    }

    @Test
    fun sweepsOnceUsagePassesTheHighWaterMark() {
        val atThreshold = (budget * 0.80).toLong()
        assertTrue(pressure.shouldSweep(atThreshold, budget, msSinceLastSweep = hour))
    }

    @Test
    fun aRecordingCameraIsNotLeftWaitingForAFixedInterval() {
        // This is the case the old six-hour schedule got wrong: 2 GiB an hour into a 10 GiB budget
        // overflows in five hours, so a six-hourly sweep arrives after the disk is already full.
        val twoHoursIn = (budget * 0.40).toLong()
        val fiveHoursIn = (budget * 0.95).toLong()
        assertFalse("not yet", pressure.shouldSweep(twoHoursIn, budget, hour))
        assertTrue("must sweep before overflow", pressure.shouldSweep(fiveHoursIn, budget, hour))
    }

    @Test
    fun sweepsAtLeastOnceADayEvenWhenIdle() {
        assertTrue(pressure.shouldSweep(usedBytes = 0, budgetBytes = budget, msSinceLastSweep = 25 * hour))
    }

    @Test
    fun aZeroBudgetIsTreatedAsFull() {
        // Defensive: a misconfigured budget must not silently disable cleanup.
        assertTrue(pressure.shouldSweep(usedBytes = 0, budgetBytes = 0, msSinceLastSweep = hour))
        assertEquals(1.0, pressure.usageRatio(0, 0), 0.0001)
    }

    @Test
    fun continuesUntilItDrainsBelowTheLowWaterMark() {
        // Stopping at 79% would trip the high mark again on the very next check.
        assertTrue(pressure.shouldContinue((budget * 0.70).toLong(), budget))
        assertFalse(pressure.shouldContinue((budget * 0.60).toLong(), budget))
    }

    @Test
    fun usageRatioIsComparable() {
        assertEquals(0.5, pressure.usageRatio(budget / 2, budget), 0.001)
    }

    @Test
    fun rejectsIncoherentThresholds() {
        try {
            RetentionPressure(highWaterMark = 0.5, lowWaterMark = 0.9)
            org.junit.Assert.fail("expected an incoherent pair to be rejected")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message!!.contains("lowWaterMark"))
        }
    }
}