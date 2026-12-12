package com.aegis.core.recording

/**
 * What to keep in the rolling buffer.
 *
 * The camera records continuously so that the seconds *before* an event exist when an event is
 * finally detected. Keeping all of it would fill the device, so unremarkable footage is
 * overwritten and only two kinds of segment survive:
 *
 *  - **protected**: an accepted detection happened, plus a margin either side;
 *  - **recent**: still inside the retention window, in case a detection is late.
 *
 * Everything else is disposable. This is the whole point of the buffer: the mount can watch for
 * days and only spend storage on the moments that mattered.
 */
data class RollingRetention(
    /** How long unremarkable footage survives before it is overwritten. */
    val keepAllForMs: Long = DEFAULT_KEEP_ALL_FOR_MS,
    /** Extends protection before the triggering moment, so the approach is included. */
    val preEventMs: Long = DEFAULT_PRE_EVENT_MS,
    /** Extends protection after the last triggering moment, so the departure is included. */
    val postEventMs: Long = DEFAULT_POST_EVENT_MS,
    /** Hard cap, applied even to protected footage, so a long event cannot fill the disk. */
    val maxProtectedBytes: Long = DEFAULT_MAX_PROTECTED_BYTES
) {
    /**
     * Decides whether a segment survives.
     *
     * @param segmentStart start of the segment, epoch millis
     * @param segmentEnd end of the segment, epoch millis
     * @param events detection timestamps that occurred while the buffer was running
     * @param now current time
     */
    fun keep(
        segmentStart: Long,
        segmentEnd: Long,
        events: List<Long>,
        now: Long
    ): Boolean {
        if (now - segmentEnd <= keepAllForMs) return true
        return events.any { it >= segmentStart - preEventMs && it <= segmentEnd + postEventMs }
    }

    /** The window protected by one detection, exposed so tests and logs agree with [keep]. */
    fun protectionWindow(eventAt: Long): LongRange =
        (eventAt - preEventMs)..(eventAt + postEventMs)

    companion object {
        /** Fifteen minutes of context, enough to review what led up to a later detection. */
        const val DEFAULT_KEEP_ALL_FOR_MS = 15L * 60L * 1000L
        /** One segment before the trigger, so the subject entering the frame is included. */
        const val DEFAULT_PRE_EVENT_MS = 60L * 1000L
        /** Two segments after, so leaving the frame is included. */
        const val DEFAULT_POST_EVENT_MS = 90L * 1000L
        const val DEFAULT_MAX_PROTECTED_BYTES = 4L * 1024L * 1024L * 1024L
    }
}
