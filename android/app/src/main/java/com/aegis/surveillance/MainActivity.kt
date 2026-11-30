package com.aegis.surveillance

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat

class MainActivity : ComponentActivity() {
    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.CAMERA)
                == PackageManager.PERMISSION_GRANTED) startMonitoringService()
            else statusView?.text = "Camera permission is required to start monitoring."
        }

    private var statusView: TextView? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        statusView = TextView(this).apply {
            text = "Aegis is ready. Grant camera permission to start the monitoring service."
            textSize = 18f
            setPadding(32, 48, 32, 32)
        }
        setContentView(statusView)
        ensurePermissions()
    }

    private fun ensurePermissions() {
        val required = buildList {
            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) add(Manifest.permission.CAMERA)
            if (android.os.Build.VERSION.SDK_INT >= 33 &&
                ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (required.isEmpty()) startMonitoringService()
        else permissionLauncher.launch(required.toTypedArray())
    }

    private fun startMonitoringService() {
        val intent = Intent(this, CameraMonitorService::class.java)
        ContextCompat.startForegroundService(this, intent)
        statusView?.text = "Monitoring service requested. Verify the ongoing notification and camera recording on this device."
    }
}
