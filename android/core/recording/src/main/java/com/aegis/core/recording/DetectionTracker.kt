package com.aegis.core.recording

/**
 * Links detections across frames so a mount follows one subject instead of whatever scored best.
 *
 * Without this, every sampled frame independently picks the most confident box. Two people in
 * frame means the mount alternates between them; one person plus one briefly-confident car means
 * it swings across the scene. The result looks like tracking but behaves like noise.
 *
 * Association is by overlap, not identity: a general detector gives no persistent id, so the best
 * available signal is "this box is where the last one was". Boxes are compared with intersection
 * over union, which is cheap, deterministic and testable without a model.
 */
class DetectionTracker(
    private val minIou: Float = DEFAULT_MIN_IOU,
    /** How long a subject may vanish before it is considered gone rather than briefly missed. */
    private val maxMissMs: Long = DEFAULT_MAX_MISS_MS
) {

    private data class Track(
        val detection: ObjectDetection,
        val lastSeenMs: Long,
        var misses: Int
    )

    private var track: Track? = null

    /** The subject currently being followed, or null when nothing qualifies. */
    fun current(): ObjectDetection? = track?.detection

    /**
     * Advances the track with a new frame's detections and reports the subject to follow.
     *
     * @param nowMs frame timestamp
     * @param detections every detection in this frame, already filtered by DetectionPolicy
     */
    fun update(nowMs: Long, detections: List<ObjectDetection>): ObjectDetection? {
        val existing = track
        if (existing == null) {
            val first = detections.firstOrNull()
            if (first != null) track = Track(first, nowMs, 0)
            return first
        }

        // Prefer the box that overlaps the tracked one, so the subject keeps being followed even
        // when a different object in the frame is more confident.
        val matched = detections
            .map { it to iou(existing.detection, it) }
            .filter { it.second >= minIou }
            .maxByOrNull { it.second }
            ?.first

        if (matched != null) {
            // Keep the original class: a momentary reclassification should not silently change
            // what the operator asked to follow.
            val keepClass = if (matched.label == existing.detection.label) {
                matched
            } else {
                matched.copy(label = existing.detection.label)
            }
            track = Track(keepClass, nowMs, 0)
            return keepClass
        }

        // Nothing overlapped. Allow a short gap - detectors drop frames routinely - then give up.
        val missed = existing.misses + 1
        if (nowMs - existing.lastSeenMs > maxMissMs) {
            val replacement = detections.firstOrNull()
            track = replacement?.let { Track(it, nowMs, 0) }
            return replacement
        }
        track = existing.copy(misses = missed)
        return null
    }

    fun reset() {
        track = null
    }

    companion object {
        /** Loose enough for a walking person at 500 ms sampling, tight enough to separate two. */
        const val DEFAULT_MIN_IOU = 0.30f
        const val DEFAULT_MAX_MISS_MS = 3_000L

        /** Intersection over union of two boxes in normalised coordinates. */
        fun iou(a: ObjectDetection, b: ObjectDetection): Float {
            val left = maxOf(a.left, b.left)
            val top = maxOf(a.top, b.top)
            val right = minOf(a.right, b.right)
            val bottom = minOf(a.bottom, b.bottom)
            val intersection = maxOf(0f, right - left) * maxOf(0f, bottom - top)
            val union = a.area + b.area - intersection
            return if (union <= 0f) 0f else intersection / union
        }
    }
}
