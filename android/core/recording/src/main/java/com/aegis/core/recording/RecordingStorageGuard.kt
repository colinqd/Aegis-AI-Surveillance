package com.aegis.core.recording

import android.os.StatFs
import java.io.File

/** Hysteresis prevents rapid start/stop cycling as free space fluctuates near the threshold. */
data class RecordingStorageGuard(
    val stopBelowBytes: Long = 512L * 1024L * 1024L,
    val resumeAboveBytes: Long = 1024L * 1024L * 1024L
) {
    init {
        require(stopBelowBytes > 0)
        require(resumeAboveBytes > stopBelowBytes)
    }

    fun shouldStop(availableBytes: Long): Boolean = availableBytes < stopBelowBytes
    fun canResume(availableBytes: Long): Boolean = availableBytes >= resumeAboveBytes

    fun availableBytes(directory: File): Long {
        val target = if (directory.exists()) directory else directory.parentFile ?: directory
        return runCatching { StatFs(target.absolutePath).availableBytes }.getOrDefault(0L)
    }
}
