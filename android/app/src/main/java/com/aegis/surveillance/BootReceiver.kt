package com.aegis.surveillance

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat

/**
 * Restarts monitoring after a device reboot so a headless install keeps recording.
 *
 * The foreground service needs the CAMERA runtime permission; if the user has not granted it
 * (or revoked it) we stay silent instead of crashing the boot broadcast.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val cameraGranted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.CAMERA
        ) == PackageManager.PERMISSION_GRANTED
        if (!cameraGranted) return
        ContextCompat.startForegroundService(
            context,
            Intent(context, CameraMonitorService::class.java)
        )
    }
}
