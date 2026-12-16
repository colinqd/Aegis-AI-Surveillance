package com.aegis.core.recording

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RollingRetentionTest {

    private val retention = RollingRetention(
        keepAllForMs = 60_000,
        preEventMs = 30_000,
        postEventMs = 45_000
    )

    private val now = 1_000_000L

    @Test
    fun recentFootageIsKeptEvenWithoutAnEvent() {
        // A detection may still arrive; discarding the last minutes would lose the approach.
        assertTrue(retention.keep(now - 40_000, now - 10_000, emptyList(), now))
    }

    @Test
    fun oldFootageWithoutAnEventIsOverwritten() {
        assertFalse(retention.keep(now - 500_000, now - 400_000, emptyList(), now))
    }

    @Test
    fun footageJustBeforeTheEventIsKept() {
        // This is the reason the buffer exists: the subject is already on screen before the
        // detector fires, so the moments leading up to it must survive.
        val eventAt = now - 300_000
        val segmentStart = eventAt - 25_000
        val segmentEnd = eventAt + 10_000
        assertTrue(retention.keep(segmentStart, segmentEnd, listOf(eventAt), now))
    }

    @Test
    fun footageAfterTheEventIsKept() {
        val eventAt = now - 300_000
        val segmentStart = eventAt + 30_000
        val segmentEnd = eventAt + 70_000
        assertTrue(retention.keep(segmentStart, segmentEnd, listOf(eventAt), now))
    }

    @Test
    fun footageOutsideTheWindowIsOverwritten() {
        val eventAt = now - 300_000
        // Ends before the pre-roll margin begins, and old enough to be out of the keep-all window.
        // Ends 130s before the event: past the 30s pre-roll margin and outside the
        // 60s keep-all window, so nothing protects it.
        assertFalse(retention.keep(eventAt - 200_000, eventAt - 130_000, listOf(eventAt), now))
        // Starts after the post-roll margin ends, and itself too old to be recent footage.
        assertFalse(retention.keep(now - 900_000, now - 800_000, listOf(eventAt), now))
    }

    @Test
    fun anyOneEventProtectsTheSegment() {
        val kept = now - 300_000
        val far = now - 900_000
        assertTrue(retention.keep(kept - 10_000, kept + 10_000, listOf(far, kept), now))
    }

    @Test
    fun protectionWindowMatchesTheKeepBoundaries() {
        val eventAt = 500_000L
        val window = retention.protectionWindow(eventAt)
        assertTrue(window.first == eventAt - 30_000)
        assertTrue(window.last == eventAt + 45_000)
    }

    @Test
    fun defaultPolicyCoversFifteenMinutesAndProtectsAroundAnEvent() {
        val policy = RollingRetention()
        val t = 10_000_000L
        assertTrue(policy.keep(t - 600_000, t - 100_000, emptyList(), t))
        assertFalse(policy.keep(t - 3_600_000, t - 3_500_000, emptyList(), t))
        val event = t - 3_000_000
        assertTrue(policy.keep(event - 60_000, event, listOf(event), t))
    }
}
