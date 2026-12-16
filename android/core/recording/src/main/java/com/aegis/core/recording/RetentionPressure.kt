package com.aegis.core.recording

/**
 * Decides when retention should actually run.
 *
 * A fixed six-hour interval is both too slow and too eager: too slow for a camera recording 2 GB
 * an hour into a 10 GB budget, which overflows long before the next sweep, and too eager for an
 * idle device where nothing needs reclaiming.
 *
 * The device records continuously, so storage pressure - not elapsed time - is what should drive
 * the sweep. A short periodic check reads the current size and asks this policy whether that is
 * enough.
 */
data class RetentionPressure(
    /** Sweep as soon as usage passes this share of the budget. */
    val highWaterMark: Double = DEFAULT_HIGH_WATER,
    /** While still above this share, keep sweeping on every check. */
    val lowWaterMark: Double = DEFAULT_LOW_WATER,
    /** Safety net: sweep at least this often even when storage is quiet. */
    val maxAgeMs: Long = DEFAULT_MAX_AGE_MS
) {
    init {
        require(highWaterMark in 0.1..1.0) { "highWaterMark must be a fraction" }
        require(lowWaterMark in 0.0..highWaterMark) { "lowWaterMark must not exceed highWaterMark" }
        require(maxAgeMs > 0) { "maxAgeMs must be positive" }
    }

    /**
     * @param usedBytes bytes currently held by recordings
     * @param budgetBytes the soft cap retention is allowed to enforce
     * @param msSinceLastSweep how long ago the last sweep completed
     */
    fun shouldSweep(usedBytes: Long, budgetBytes: Long, msSinceLastSweep: Long): Boolean {
        if (msSinceLastSweep >= maxAgeMs) return true
        if (budgetBytes <= 0) return true
        val ratio = usedBytes.toDouble() / budgetBytes.toDouble()
        return ratio >= highWaterMark
    }

    /**
     * Whether to keep sweeping after a pass, so one check drains back to the low water mark rather
     * than stopping just below the high one and re-triggering immediately.
     */
    fun shouldContinue(usedBytes: Long, budgetBytes: Long): Boolean {
        if (budgetBytes <= 0) return true
        return usedBytes.toDouble() / budgetBytes.toDouble() > lowWaterMark
    }

    fun usageRatio(usedBytes: Long, budgetBytes: Long): Double =
        if (budgetBytes <= 0) 1.0 else usedBytes.toDouble() / budgetBytes.toDouble()

    companion object {
        /** 80% of the budget: enough headroom to finish the sweep before overflow. */
        const val DEFAULT_HIGH_WATER = 0.80
        /** Drain to 65% so the next check is not another immediate sweep. */
        const val DEFAULT_LOW_WATER = 0.65
        /** Even with nothing new, sweep once a day to age out old footage. */
        const val DEFAULT_MAX_AGE_MS = 24L * 60L * 60L * 1000L
    }
}
