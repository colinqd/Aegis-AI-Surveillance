package com.aegis.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class PtzCommandClientTest {

    @Test
    fun endpointMatchesTheEdgeContract() {
        assertEquals(
            "https://nas.example:9443/api/v1/sites/test-site-01/devices/dev-1/ptz/commands",
            EdgeEndpoints.ptzCommands("https://nas.example:9443/", "test-site-01", "dev-1")
        )
    }

    @Test
    fun acceptsTargetsInsideTheMechanicalRange() {
        PtzCommandClient.validateTarget(8f, 35f)
        PtzCommandClient.validateTarget(172f, 145f)
        PtzCommandClient.validateTarget(90f, 90f)
    }

    @Test
    fun rejectsPanOutsideTheRange() {
        assertRejected(7.9f, 90f, "Pan")
        assertRejected(172.1f, 90f, "Pan")
    }

    @Test
    fun rejectsTiltOutsideTheRange() {
        assertRejected(90f, 34.9f, "Tilt")
        assertRejected(90f, 145.1f, "Tilt")
    }

    @Test
    fun rejectsNonFiniteAngles() {
        assertRejected(Float.NaN, 90f, "有限")
        assertRejected(90f, Float.POSITIVE_INFINITY, "有限")
    }

    @Test
    fun validityWindowIsBounded() {
        PtzCommandClient.validateValidity(1)
        PtzCommandClient.validateValidity(1000)
        for (invalid in listOf(0, -1, 1001)) {
            try {
                PtzCommandClient.validateValidity(invalid)
                fail("expected $invalid to be rejected")
            } catch (error: IllegalArgumentException) {
                assertTrue(error.message!!.contains("毫秒"))
            }
        }
    }

    @Test
    fun mapsEdgeErrorCodesToActionableMessages() {
        assertTrue(
            PtzCommandClient.friendlyDetail("ptz_executor_not_configured").contains("绑定")
        )
        assertTrue(
            PtzCommandClient.friendlyDetail("ptz_executor_device_not_found").contains("不存在")
        )
        // Unknown codes must surface verbatim rather than being swallowed.
        assertEquals(
            "something_new", PtzCommandClient.friendlyDetail("something_new")
        )
        assertEquals("", PtzCommandClient.friendlyDetail(""))
    }

    private fun assertRejected(pan: Float, tilt: Float, expectedFragment: String) {
        try {
            PtzCommandClient.validateTarget(pan, tilt)
            fail("expected pan=$pan tilt=$tilt to be rejected")
        } catch (error: IllegalArgumentException) {
            assertTrue(
                "message was: ${error.message}",
                error.message!!.contains(expectedFragment)
            )
        }
    }
}
