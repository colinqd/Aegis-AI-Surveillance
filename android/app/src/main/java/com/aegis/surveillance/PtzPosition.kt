/**
 * The mount's last commanded position, shared between the manual controls and automatic tracking.
 *
 * Two code paths command the mount: a person using the manual controls, and tracking following a
 * detection. Tracking dead-reckons the current angle from what it last asked for, so a manual
 * move that this object never hears about leaves tracking working from a stale base - the mount
 * jumps back to the old guess before it starts following.
 */
object PtzPosition {
    const val HOME_PAN_DEG = 90f
    const val HOME_TILT_DEG = 90f

    @Volatile
    var panDeg: Float = HOME_PAN_DEG
        private set

    @Volatile
    var tiltDeg: Float = HOME_TILT_DEG
        private set

    /** Records where the mount was just told to go. */
    fun record(panDeg: Float, tiltDeg: Float) {
        this.panDeg = panDeg
        this.tiltDeg = tiltDeg
    }

    fun recordHome() = record(HOME_PAN_DEG, HOME_TILT_DEG)
}