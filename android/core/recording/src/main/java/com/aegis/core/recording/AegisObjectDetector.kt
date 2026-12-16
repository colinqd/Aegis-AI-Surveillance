package com.aegis.core.recording

import android.content.Context
import android.graphics.Bitmap
import android.util.Log
import org.tensorflow.lite.support.image.TensorImage
import org.tensorflow.lite.task.core.BaseOptions
import org.tensorflow.lite.task.vision.detector.ObjectDetector
import java.io.Closeable

/**
 * On-device object detection using an EfficientDet-Lite0 TFLite model.
 *
 * The model ships as an app asset. When it is missing or fails to load, [isReady] stays false
 * and the caller keeps working with frame-difference motion only: a missing AI model must
 * degrade the product, not break the surveillance loop.
 *
 * Detection is CPU-bound and comparatively slow, so callers must throttle it; this class does
 * not schedule anything.
 */
class AegisObjectDetector private constructor(
    private val detector: ObjectDetector,
    val modelId: String
) : Closeable {

    fun detect(bitmap: Bitmap): List<ObjectDetection> {
        val width = bitmap.width.toFloat().coerceAtLeast(1f)
        val height = bitmap.height.toFloat().coerceAtLeast(1f)
        return detector.detect(TensorImage.fromBitmap(bitmap)).mapNotNull { detection ->
            val category = detection.categories.maxByOrNull { it.score } ?: return@mapNotNull null
            val box = detection.boundingBox
            ObjectDetection(
                label = category.label,
                confidence = category.score,
                left = (box.left / width).coerceIn(0f, 1f),
                top = (box.top / height).coerceIn(0f, 1f),
                right = (box.right / width).coerceIn(0f, 1f),
                bottom = (box.bottom / height).coerceIn(0f, 1f)
            )
        }
    }

    override fun close() {
        runCatching { detector.close() }
    }

    companion object {
        const val TAG = "AegisObjectDetector"
        const val DEFAULT_MODEL_ASSET = "efficientdet_lite0.tflite"
        const val MODEL_VERSION = "v1"

        /** Returns null when the model is absent or cannot be loaded. */
        fun create(
            context: Context,
            modelAsset: String = DEFAULT_MODEL_ASSET,
            numThreads: Int = 2
        ): AegisObjectDetector? {
            val present = runCatching {
                context.assets.open(modelAsset).close()
                true
            }.getOrElse { false }
            if (!present) {
                Log.w(TAG, "ai_model_missing asset=$modelAsset")
                return null
            }
            return runCatching {
                val options = ObjectDetector.ObjectDetectorOptions.builder()
                    .setBaseOptions(
                        BaseOptions.builder().setNumThreads(numThreads).build()
                    )
                    .setMaxResults(10)
                    // Threshold here is deliberately permissive; DetectionPolicy applies the
                    // product rule so eventing and tracking share one definition.
                    .setScoreThreshold(0.35f)
                    .build()
                val detector = ObjectDetector.createFromFileAndOptions(context, modelAsset, options)
                AegisObjectDetector(detector, modelAsset)
            }.onFailure {
                Log.e(TAG, "ai_model_load_failed asset=$modelAsset", it)
            }.getOrNull()
        }
    }
}
