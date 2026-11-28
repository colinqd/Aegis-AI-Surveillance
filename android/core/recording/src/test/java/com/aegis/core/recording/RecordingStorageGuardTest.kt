package com.aegis.core.recording

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingStorageGuardTest {
    private val guard = RecordingStorageGuard()

    @Test fun stopsWhenFreeSpaceFallsBelowCriticalThreshold() {
        assertTrue(guard.shouldStop(511L * 1024L * 1024L))
        assertFalse(guard.shouldStop(512L * 1024L * 1024L))
    }

    @Test fun resumesOnlyAfterHigherRecoveryThreshold() {
        assertFalse(guard.canResume(900L * 1024L * 1024L))
        assertTrue(guard.canResume(1024L * 1024L * 1024L))
    }
}
