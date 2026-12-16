package com.aegis.core.network

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.util.Log
import org.json.JSONObject
import okhttp3.HttpUrl.Companion.toHttpUrl
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import java.util.UUID

data class NasSyncConfig(
    val baseUrl: String,
    val siteId: String,
    val deviceId: String,
    val bearerToken: String
)

/** Stores the NAS bearer credential encrypted with an Android Keystore AES-GCM key. */
object NasSyncConfigStore {
    private const val PREFS = "aegis_nas_sync"
    private const val CONFIG_KEY = "encrypted_config"
    private const val KEY_ALIAS = "aegis.nas.sync.aes"

    fun save(context: Context, config: NasSyncConfig) {
        val normalizedBaseUrl = config.baseUrl.trim().trimEnd('/')
        val normalizedSiteId = config.siteId.trim()
        val normalizedDeviceId = config.deviceId.trim()
        val parsedUrl = normalizedBaseUrl.toHttpUrl()
        require(parsedUrl.isHttps && parsedUrl.username.isEmpty() && parsedUrl.password.isEmpty()
            && parsedUrl.query == null && parsedUrl.fragment == null) {
            "NAS endpoint must be a clean HTTPS base URL"
        }
        requireSiteId(normalizedSiteId)
        requireUuid(normalizedDeviceId, "Device ID")
        val canonicalSiteId = normalizedSiteId
        val canonicalDeviceId = UUID.fromString(normalizedDeviceId).toString()
        require(config.bearerToken.trim().length >= 24)
        val normalized = config.copy(
            baseUrl = normalizedBaseUrl,
            siteId = canonicalSiteId,
            deviceId = canonicalDeviceId,
            bearerToken = config.bearerToken.trim()
        )
        val plain = JSONObject()
            .put("baseUrl", normalized.baseUrl)
            .put("siteId", normalized.siteId)
            .put("deviceId", normalized.deviceId)
            .put("bearerToken", normalized.bearerToken)
            .toString()
            .toByteArray(Charsets.UTF_8)

        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val encrypted = cipher.doFinal(plain)
        val payload = cipher.iv + encrypted
        val saved = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(CONFIG_KEY, Base64.encodeToString(payload, Base64.NO_WRAP))
            .commit()
        check(saved) { "NAS 配置未能持久化到设备本地存储。" }
    }

    fun load(context: Context): NasSyncConfig? {
        val encoded = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(CONFIG_KEY, null) ?: return null
        return runCatching {
            val payload = Base64.decode(encoded, Base64.NO_WRAP)
            require(payload.size > IV_LENGTH)
            val iv = payload.copyOfRange(0, IV_LENGTH)
            val encrypted = payload.copyOfRange(IV_LENGTH, payload.size)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(128, iv))
            val json = JSONObject(String(cipher.doFinal(encrypted), Charsets.UTF_8))
            NasSyncConfig(
                baseUrl = json.getString("baseUrl"),
                siteId = json.getString("siteId"),
                deviceId = json.getString("deviceId"),
                bearerToken = json.getString("bearerToken")
            )
        }.onFailure {
            Log.e(TAG, "nas_sync_config_unreadable: " + it.javaClass.simpleName)
        }.getOrNull()
    }

    fun clear(context: Context) {
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .remove(CONFIG_KEY)
            .apply()
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keyStore.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    private fun requireSiteId(value: String) {
        require(Regex("[A-Za-z0-9][A-Za-z0-9_-]{0,35}").matches(value)) {
            "Site ID 仅允许 1-36 位英文字母、数字、连字符或下划线。"
        }
    }

    private fun requireUuid(value: String, label: String) {
        val parsed = runCatching { UUID.fromString(value) }.getOrNull()
        require(parsed != null && parsed.toString().equals(value, ignoreCase = true)) {
            label + " 必须是有效的 UUID。"
        }
    }

    private const val TAG = "AegisNasSync"
    private const val IV_LENGTH = 12
}
