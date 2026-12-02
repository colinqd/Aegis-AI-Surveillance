package com.aegis.core.recording

/**
 * One detected object, in normalised image coordinates (0..1, origin top-left).
 *
 * Deliberately independent of any TFLite type so the selection policy can be unit-tested
 * without loading a model.
 */
data class ObjectDetection(
    val label: String,
    val confidence: Float,
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float
) {
    val centreX: Double get() = ((left + right) / 2f).toDouble()
    val centreY: Double get() = ((top + bottom) / 2f).toDouble()

    val width: Float get() = (right - left).coerceAtLeast(0f)
    val height: Float get() = (bottom - top).coerceAtLeast(0f)

    /** Fraction of the frame covered by the box; a 2-pixel false positive should not steer. */
    val area: Float get() = width * height
}

/**
 * Chooses which detection, if any, is worth acting on.
 *
 * Kept pure so the rules are testable without a model, a camera or a device: models produce
 * many low-confidence boxes and small spurious ones, and both eventing and tracking must agree
 * on what counts as "a real object".
 */
object DetectionPolicy {

    /** Below this a detection is noise for our purposes. */
    const val MIN_CONFIDENCE = 0.45f

    /** Below this fraction of the frame a box is too small to be meaningful. */
    const val MIN_AREA = 0.01f

    /** Classes we are willing to event on and follow, in preference order. */
    val TRACKED_LABELS = listOf("person")

    /**
     * Returns the highest-confidence acceptable detection whose label is in [labels],
     * or null when nothing qualifies.
     */
    fun selectPrimary(
        detections: List<ObjectDetection>,
        labels: List<String> = TRACKED_LABELS,
        minConfidence: Float = MIN_CONFIDENCE,
        minArea: Float = MIN_AREA
    ): ObjectDetection? = detections
        .asSequence()
        .filter { it.label in labels }
        .filter { it.confidence >= minConfidence }
        .filter { it.area >= minArea }
        .maxByOrNull { it.confidence }
}
