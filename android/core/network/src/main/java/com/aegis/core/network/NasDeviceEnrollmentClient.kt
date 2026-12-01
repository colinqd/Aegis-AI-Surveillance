package com.aegis.core.network

import android.content.Context
import android.os.Build
import org.json.JSONObject
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.HttpUrl.Companion.toHttpUrl
import java.util.UUID
import java.util.concurrent.TimeUnit

data class DeviceEnrollmentResult(
    val deviceId: String,
    val siteId: String,
    val deviceToken: String,
    val tokenExpiresAt: String
)

/**
 * Exchanges a one-time Edge enrollment grant for a device-scoped credential.
 * The returned token is intended to be stored immediately with NasSyncConfigStore;
 * it must never be logged or displayed.
 */
object NasDeviceEnrollmentClient {
    private const val IDENTITY_PREFS = "aegis_device_identity"
    private const val DEVICE_CODE_KEY = "device_code"
    private val jsonMediaType = "application/json; charset=utf-8".toMediaType()

    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .callTimeout(45, TimeUnit.SECONDS)
        .build()

    suspend fun enroll(
        context: Context,
        baseUrlInput: String,
        siteIdInput: String,
        enrollmentCodeInput: String,
        appVersion: String
    ): DeviceEnrollmentResult = withContext(Dispatchers.IO) {
        val baseUrl = baseUrlInput.trim().trimEnd('/')
        val parsedBaseUrl = baseUrl.toHttpUrl()
        require(parsedBaseUrl.isHttps && parsedBaseUrl.username.isEmpty() &&
            parsedBaseUrl.password.isEmpty() && parsedBaseUrl.query == null &&
            parsedBaseUrl.fragment == null) {
            "Edge 地址必须是有效的 HTTPS 基础地址，不能包含用户名、密码、查询参数或片段。"
        }

        val siteId = siteIdInput.trim()
        val parsedSiteId = runCatching { UUID.fromString(siteId) }.getOrNull()
        require(parsedSiteId != null && parsedSiteId.toString().equals(siteId, ignoreCase = true)) {
            "Site ID 必须是有效的 UUID。"
        }

        val enrollmentCode = enrollmentCodeInput.trim()
        require(enrollmentCode.length >= 20) { "注册码长度不足，请检查 NAS 端生成的注册码。" }

        val endpoint = parsedBaseUrl.newBuilder()
            .addPathSegment("api")
            .addPathSegment("v1")
            .addPathSegment("devices")
            .addPathSegment("enroll")
            .build()

        val deviceName = listOf(Build.MANUFACTURER, Build.MODEL)
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .distinct()
            .joinToString(" ")
            .take(160)
            .ifBlank { "Android device" }

        val payload = JSONObject()
            .put("enrollment_code", enrollmentCode)
            .put("device_code", deviceCode(context))
            .put("device_name", deviceName)
            .put("platform", "android")
            .put("app_version", appVersion.ifBlank { "unknown" })
            .put(
                "capabilities",
                JSONObject()
                    .put("camera", true)
                    .put("recording_container", "mp4")
                    .put("recording_codec", "video/avc")
            )
            .toString()
            .toRequestBody(jsonMediaType)

        val request = Request.Builder()
            .url(endpoint)
            .post(payload)
            .header("Accept", "application/json")
            .build()

        client.newCall(request).execute().use { response ->
            val responseBody = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                val detail = runCatching {
                    JSONObject(responseBody).optString("detail").take(160)
                }.getOrNull().orEmpty()
                val suffix = if (detail.isBlank()) "" else "：$detail"
                throw IllegalStateException("设备注册失败（HTTP ${response.code}）$suffix")
            }

            val json = JSONObject(responseBody)
            val deviceId = json.getString("device_id")
            val responseSiteId = json.getString("site_id")
            val deviceToken = json.getString("device_token")
            val expiresAt = json.optString("token_expires_at")
            require(UUID.fromString(deviceId).toString().equals(deviceId, ignoreCase = true)) {
                "Edge 返回的 Device ID 格式无效。"
            }
            require(UUID.fromString(responseSiteId).toString().equals(responseSiteId, ignoreCase = true)) {
                "Edge 返回的 Site ID 格式无效。"
            }
            require(responseSiteId.equals(siteId, ignoreCase = true)) {
                "此注册码属于其他站点，请核对 Site ID。"
            }
            require(deviceToken.length >= 24) { "Edge 返回的设备凭据无效。" }

            DeviceEnrollmentResult(
                deviceId = deviceId,
                siteId = responseSiteId,
                deviceToken = deviceToken,
                tokenExpiresAt = expiresAt
            )
        }
    }

    private fun deviceCode(context: Context): String {
        val preferences = context.applicationContext.getSharedPreferences(
            IDENTITY_PREFS,
            Context.MODE_PRIVATE
        )
        preferences.getString(DEVICE_CODE_KEY, null)?.let { return it }

        val generated = UUID.randomUUID().toString()
        preferences.edit().putString(DEVICE_CODE_KEY, generated).apply()
        return preferences.getString(DEVICE_CODE_KEY, generated) ?: generated
    }
}
