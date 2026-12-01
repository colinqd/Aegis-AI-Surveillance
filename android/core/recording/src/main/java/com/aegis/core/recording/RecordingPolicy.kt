package com.aegis.core.recording

data class RecordingPolicy(
    val segmentSeconds: Int = 45,
    val preEventSeconds: Int = 10,
    val postEventSeconds: Int = 20,
    val targetBitrate: Int = 4_000_000
) {
    init {
        require(segmentSeconds in 30..60)
        require(preEventSeconds in 0..30)
        require(postEventSeconds in 0..300)
        require(targetBitrate in 250_000..20_000_000)
    }
}
