package com.aegis.core.recording

/**
 * Decides how often to run detection.
 *
 * A fixed 500 ms cadence is a compromise that suits neither case: a subject crossing the frame in
 * a second may be sampled twice or missed entirely, while an empty scene spends battery on
 * inference that finds nothing. Detection is also the most expensive thing the phone does, so the
 * cadence is the main lever on power.
 *
 * The rule: sample faster when something is being followed or has just been seen, slower when the
 * scene has been empty for a while. The slow end is still frequent enough that a person walking
 * into an empty scene is caught within about a second.
 */
data class DetectionCadence(
    /** While tracking a subject, or shortly after one was seen. */
    val activeIntervalMs: Long = DEFAULT_ACTIVE_MS,
    /** An empty scene: cheap, still catches an arrival. */
    val idleIntervalMs: Long = DEFAULT_IDLE_MS,
    /** How long after the last detection the cadence stays fast. */
    val activeForMs: Long = DEFAULT_ACTIVE_FOR_MS
) {
    init {
        require(activeIntervalMs > 0) { "activeIntervalMs must be positive" }
        require(idleIntervalMs >= activeIntervalMs) { "idle cadence must not be faster than active" }
        require(activeForMs >= 0) { "activeForMs must not be negative" }
    }

    /**
     * The interval to use now.
     *
     * @param nowMs current time
     * @param lastDetectionMs when a tracked subject was last seen; 0 when none has been seen
     * @param tracking whether a subject is currently being followed
     */
    fun intervalFor(nowMs: Long, lastDetectionMs: Long, tracking: Boolean): Long {
        if (tracking) return activeIntervalMs
        if (lastDetectionMs == 0L) return idleIntervalMs
        if (nowMs - lastDetectionMs <= activeForMs) return activeIntervalMs
        return idleIntervalMs
    }

    /** Whether detection should run at [nowMs], given when it last ran. */
    fun isDue(nowMs: Long, lastRunMs: Long, lastDetectionMs: Long, tracking: Boolean): Boolean {
        val interval = intervalFor(nowMs, lastDetectionMs, tracking)
        return nowMs - lastRunMs >= interval
    }

    companion object {
        /** Fast enough to catch a subject walking through and to keep tracking smooth. */
        const val DEFAULT_ACTIVE_MS = 250L
        /** An empty scene: a quarter of the inference load, still alert within a second. */
        const val DEFAULT_IDLE_MS = 1_000L
        /** Stay fast for a while after a sighting, since subjects reappear. */
        const val DEFAULT_ACTIVE_FOR_MS = 30_000L
    }
}
