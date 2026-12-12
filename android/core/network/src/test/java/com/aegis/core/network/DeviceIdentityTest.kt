package com.aegis.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.util.UUID

class DeviceIdentityTest {

    private fun derive(
        androidId: String = "9774d56d682e549c",
        manufacturer: String = "Xiaomi",
        model: String = "M2012K10C",
        pkg: String = "com.aegis.surveillance"
    ) = DeviceIdentity.deriveDeviceCode(androidId, manufacturer, model, pkg)

    @Test
    fun sameDeviceProducesTheSameCode() {
        // This is the whole point: a reinstall must reproduce the identity, so Edge can match
        // the existing device row instead of creating a second one.
        assertEquals(derive(), derive())
    }

    @Test
    fun differentDeviceProducesADifferentCode() {
        assertNotEquals(derive(androidId = "aaaaaaaaaaaaaaaa"), derive(androidId = "bbbbbbbbbbbbbbbb"))
    }

    @Test
    fun differentModelProducesADifferentCode() {
        assertNotEquals(derive(model = "M2012K10C"), derive(model = "Pixel 7"))
    }

    @Test
    fun outputIsAValidCanonicalUuid() {
        val code = derive()
        // The server and the stored config both validate this shape.
        assertEquals(code, UUID.fromString(code).toString())
    }

    @Test
    fun rawIdentifiersDoNotAppearInTheOutput() {
        val code = derive(androidId = "9774d56d682e549c")
        assertTrue(code.isNotBlank())
        assertTrue("raw ANDROID_ID leaked into the code", !code.contains("9774d56d682e549c"))
    }

    @Test
    fun missingAndroidIdIsRejectedRatherThanSilentlyShared() {
        // Falling back to a constant would make every affected device share one identity,
        // which is worse than failing loudly at enrollment.
        try {
            derive(androidId = "")
            fail("expected a blank ANDROID_ID to be rejected")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message!!.contains("ANDROID_ID"))
        }
    }

    @Test
    fun packageNameSeparatesAppsOnTheSameDevice() {
        assertNotEquals(
            derive(pkg = "com.aegis.surveillance"),
            derive(pkg = "com.aegis.surveillance.debug")
        )
    }
}
