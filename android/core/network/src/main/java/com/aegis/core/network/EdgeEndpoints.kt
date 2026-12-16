package com.aegis.core.network

object EdgeEndpoints {
    fun heartbeat(baseUrl: String, deviceId: String): String =
        "${baseUrl.trimEnd('/')}/api/v1/devices/$deviceId/heartbeat"

    fun events(baseUrl: String): String = "${baseUrl.trimEnd('/')}/api/v1/events"

    fun eventRecordings(baseUrl: String, eventId: String): String =
        "${baseUrl.trimEnd('/')}/api/v1/events/$eventId/recordings"

    fun recording(baseUrl: String, siteId: String, deviceId: String, segmentId: String): String =
        "${baseUrl.trimEnd('/')}/api/v1/sites/$siteId/devices/$deviceId/recordings/$segmentId"

    fun ptzCommands(baseUrl: String, siteId: String, deviceId: String): String =
        "${baseUrl.trimEnd('/')}/api/v1/sites/$siteId/devices/$deviceId/ptz/commands"

    fun ptzCommandTopic(siteId: String, deviceId: String): String =
        "aegis/v1/$siteId/$deviceId/ptz/cmd"

    fun ptzStateTopic(siteId: String, deviceId: String): String =
        "aegis/v1/$siteId/$deviceId/ptz/state"
}
