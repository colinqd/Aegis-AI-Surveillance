package com.aegis.core.ai

data class Detection(
    val label: String,
    val confidence: Float,
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float
)

interface InferenceEngine : AutoCloseable {
    suspend fun detect(image: ByteArray, width: Int, height: Int): List<Detection>
}
