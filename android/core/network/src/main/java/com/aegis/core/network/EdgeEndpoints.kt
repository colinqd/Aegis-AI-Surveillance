package com.aegis.core.network

object EdgeEndpoints {
    fun heartbeat(baseUrl: String, deviceId: String): String =
        "${baseUrl.trimEnd('/')}/api/v1/devices/$deviceId/heartbeat"

    fun events(baseUrl: String): String = "${baseUrl.trimEnd('/')}/api/v1/events"

    fun ptzCommandTopic(siteId: String, deviceId: String): String =
        "aegis/v1/$siteId/$deviceId/ptz/cmd"

    fun ptzStateTopic(siteId: String, deviceId: String): String =
        "aegis/v1/$siteId/$deviceId/ptz/state"
}
