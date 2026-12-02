package com.aegis.core.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.UUID

enum class PtzMode { TRACK, MANUAL, HOME, STOP }

data class PtzCommandResult(val commandId: String, val duplicate: Boolean)

/**
 * Issues pan/tilt commands through the Edge control channel.
 *
 * The Android device is the controller: it computes where the mount should look and posts a
 * short-lived target. Edge delivers it to the ESP32 executor exactly once and drops it after
 * `validForMs`, so a command that arrives late is never acted on.
 *
 * Angle bounds are validated here to fail fast with an actionable message; they are not the
 * safety mechanism. The executor still clamps travel, applies slew limits and enforces its
 * deadman.
 */
object PtzCommandClient {
    const val PAN_MIN_DEG = 8f
    const val PAN_MAX_DEG = 172f
    const val TILT_MIN_DEG = 35f
    const val TILT_MAX_DEG = 145f
    const val MIN_VALID_FOR_MS = 1
    const val MAX_VALID_FOR_MS = 1000

    /**
     * Validates a target before it is sent.
     *
     * Kept as a pure function so the bounds are unit-tested without an HTTP stack.
     */
    fun validateTarget(panDegrees: Float, tiltDegrees: Float) {
        require(panDegrees.isFinite() && tiltDegrees.isFinite()) { "云台角度必须是有限数值。" }
        require(panDegrees in PAN_MIN_DEG..PAN_MAX_DEG) {
            "Pan 角度必须在 $PAN_MIN_DEG 到 $PAN_MAX_DEG 度之间。"
        }
        require(tiltDegrees in TILT_MIN_DEG..TILT_MAX_DEG) {
            "Tilt 角度必须在 $TILT_MIN_DEG 到 $TILT_MAX_DEG 度之间。"
        }
    }

    fun validateValidity(validForMs: Int) {
        require(validForMs in MIN_VALID_FOR_MS..MAX_VALID_FOR_MS) {
            "命令有效期必须在 $MIN_VALID_FOR_MS 到 $MAX_VALID_FOR_MS 毫秒之间。"
        }
    }

    /**
     * Turns an Edge error code into an actionable message.
     *
     * Kept pure so the mapping is unit-tested; an operator reading "HTTP 409" learns nothing,
     * while "no executor bound" points straight at the fix.
     */
    fun friendlyDetail(detail: String): String = when (detail) {
        "ptz_executor_not_configured" -> "该设备尚未绑定云台执行器，请先在控制台完成绑定。"
        "ptz_executor_device_not_found" -> "绑定的云台执行器不存在或不属于本站点。"
        "ptz_device_scope_mismatch" -> "设备与站点作用域不匹配，请重新注册设备。"
        "ptz_command_id_conflict" -> "命令 ID 已被其他命令占用，请重试。"
        "" -> ""
        else -> detail
    }

    suspend fun issue(
        config: NasSyncConfig,
        mode: PtzMode,
        panDegrees: Float? = null,
        tiltDegrees: Float? = null,
        validForMs: Int = DEFAULT_VALID_FOR_MS,
        commandId: String = UUID.randomUUID().toString()
    ): PtzCommandResult = withContext(Dispatchers.IO) {
        validateValidity(validForMs)
        if (mode == PtzMode.TRACK || mode == PtzMode.MANUAL) {
            requireNotNull(panDegrees) { "TRACK 与 MANUAL 模式必须提供 Pan 角度。" }
            requireNotNull(tiltDegrees) { "TRACK 与 MANUAL 模式必须提供 Tilt 角度。" }
            validateTarget(panDegrees, tiltDegrees)
        }

        val payload = JSONObject().apply {
            put("command_id", commandId)
            put("mode", mode.name)
            put("valid_for_ms", validForMs)
            if (panDegrees != null && tiltDegrees != null) {
                put("pan_target_deg", panDegrees.toDouble())
                put("tilt_target_deg", tiltDegrees.toDouble())
            }
        }.toString()

        val request = Request.Builder()
            .url(EdgeEndpoints.ptzCommands(config.baseUrl, config.siteId, config.deviceId))
            .post(payload.toRequestBody(EdgeHttp.json))
            .header("Authorization", "Bearer ${config.bearerToken}")
            .header("X-Device-ID", config.deviceId)
            .header("Accept", "application/json")
            .build()

        EdgeHttp.client.newCall(request).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                val detail = runCatching { JSONObject(body).optString("detail") }.getOrNull().orEmpty()
                val friendly = friendlyDetail(detail)
                val suffix = if (friendly.isBlank()) "" else "：$friendly"
                throw IllegalStateException("云台命令被拒绝（HTTP ${response.code}）$suffix")
            }
            AegisRuntimeStatus.ptzActive = true
            val json = JSONObject(body)
            PtzCommandResult(
                commandId = json.optString("command_id").ifBlank { commandId },
                duplicate = json.optBoolean("duplicate", false)
            )
        }
    }

    private const val DEFAULT_VALID_FOR_MS = 800
}
