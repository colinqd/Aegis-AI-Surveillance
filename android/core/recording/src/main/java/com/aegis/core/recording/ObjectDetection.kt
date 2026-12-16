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

    /**
     * Classes the installation cares about, in preference order.
     *
     * Only these four: a person, a dog, a cat, or a vehicle. COCO also contains eighty other
     * classes; eventing on all of them would fill storage with irrelevant clips, which is the
     * opposite of what this list exists for.
     *
     * The order decides which of several simultaneous detections is treated as primary, so a
     * person outranks a car in the same frame.
     */
    val TRACKED_LABELS = listOf("person", "dog", "cat", "car")

    /** COCO names vehicles can also appear under; kept separate so the preference stays explicit. */
    val VEHICLE_LABELS = listOf("car", "truck", "bus", "motorcycle", "bicycle")

    /**
     * Picks the detection that should drive an event or the mount.
     *
     * Rank is by class first, then confidence: a person at 0.50 outranks a car at 0.95, because
     * the caller asked for a person and a confident car is not a substitute. Within one class
     * the most confident box wins.
     */
    fun selectPrimary(
        detections: List<ObjectDetection>,
        labels: List<String> = TRACKED_LABELS,
        minConfidence: Float = MIN_CONFIDENCE,
        minArea: Float = MIN_AREA
    ): ObjectDetection? = selectAll(detections, labels, minConfidence, minArea).firstOrNull()

    /** All qualifying detections, most important first. */
    fun selectAll(
        detections: List<ObjectDetection>,
        labels: List<String> = TRACKED_LABELS,
        minConfidence: Float = MIN_CONFIDENCE,
        minArea: Float = MIN_AREA
    ): List<ObjectDetection> = detections
        .asSequence()
        .filter { it.label in labels }
        .filter { it.confidence >= minConfidence }
        .filter { it.area >= minArea }
        .sortedWith(compareBy<ObjectDetection> { labels.indexOf(it.label) }
            .thenByDescending { it.confidence })
        .toList()
}
