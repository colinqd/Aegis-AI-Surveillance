package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Test

class RecordingPolicyTest {
    @Test
    fun defaultsUseFortyFiveSecondSegments() {
        assertEquals(45, RecordingPolicy().segmentSeconds)
    }

    @Test(expected = IllegalArgumentException::class)
    fun segmentMustNotBeShorterThanThirtySeconds() {
        RecordingPolicy(segmentSeconds = 29)
    }

    @Test(expected = IllegalArgumentException::class)
    fun segmentMustNotExceedSixtySeconds() {
        RecordingPolicy(segmentSeconds = 61)
    }
}
