package com.aegis.core.network

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import java.time.Instant
import java.util.concurrent.TimeUnit

/** Shared HTTP plumbing for the low-volume Edge control-plane calls. */
object EdgeHttp {
    val json: okhttp3.MediaType = "application/json".toMediaType()

    val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .callTimeout(45, TimeUnit.SECONDS)
        .build()

    /** UTC timestamp in the ISO-8601 form the Edge schemas accept. */
    fun nowIso(): String = Instant.now().toString()
}
