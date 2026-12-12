package com.aegis.core.network

import android.annotation.SuppressLint
import android.content.Context
import android.os.Build
import android.provider.Settings
import java.security.MessageDigest
import java.util.UUID

/**
 * Derives the identity this installation presents at enrollment.
 *
 * The bug this replaces: a fresh `UUID.randomUUID()` per enrollment meant reinstalling the app
 * created a *second* device row instead of recovering the first, stranding the previous row's
 * recordings, events and PTZ bindings.
 *
 * Android has no identifier that survives an uninstall on modern versions, so the goal is not
 * perfection but stability across the cases that actually happen:
 *
 *  - the app is reinstalled but the device is the same,
 *  - app data is cleared,
 *  - the same APK is installed on a different phone.
 *
 * The code is a hash of identifiers that survive uninstall, so a reinstall reproduces the same
 * value and Edge can recognise the device again. It is deliberately *not* a secret: Edge still
 * authenticates with the device token, and the code is only an inventory key.
 */
object DeviceIdentity {

    /** Stable across reinstall; changes if the phone is factory reset. */
    @SuppressLint("HardwareIds")
    private fun androidId(context: Context): String =
        runCatching {
            Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID)
        }.getOrNull().orEmpty()

    /**
     * Builds the enrollment code from the values that identify *this device this app is
     * installed on*, then hashes them so the raw identifiers never reach the server.
     */
    fun deriveDeviceCode(
        androidId: String,
        manufacturer: String,
        model: String,
        packageName: String
    ): String {
        // A missing ANDROID_ID would otherwise collapse every such device into one identity,
        // so it is required rather than silently substituted.
        require(androidId.isNotBlank()) { "ANDROID_ID is unavailable; cannot derive a stable identity." }
        val material = listOf(androidId, manufacturer, model, packageName).joinToString("|")
        val digest = MessageDigest.getInstance("SHA-256").digest(material.toByteArray(Charsets.UTF_8))
        // Format as a UUID-shaped string so the existing server/client validation still applies.
        return formatAsUuid(digest)
    }

    fun deriveDeviceCode(context: Context): String = deriveDeviceCode(
        androidId = androidId(context),
        manufacturer = Build.MANUFACTURER.orEmpty(),
        model = Build.MODEL.orEmpty(),
        packageName = context.packageName
    )

    /** Renders the first 16 bytes of a digest as a canonical UUID string. */
    private fun formatAsUuid(digest: ByteArray): String {
        val buffer = java.nio.ByteBuffer.wrap(digest, 0, 16)
        return UUID(buffer.long, buffer.long).toString()
    }
}
