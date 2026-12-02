package com.aegis.surveillance

import android.content.Context

/**
 * Whether the device should steer the mount toward motion it sees.
 *
 * Off by default: automatically moving a mount is a physical action, so it stays opt-in until
 * an operator turns it on for a specific installation.
 */
object PtzTrackingPreference {
    private const val FILE = "aegis.ptz"
    private const val KEY_ENABLED = "tracking_enabled"

    fun isEnabled(context: Context): Boolean = prefs(context).getBoolean(KEY_ENABLED, false)

    fun setEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean(KEY_ENABLED, enabled).apply()
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)
}
