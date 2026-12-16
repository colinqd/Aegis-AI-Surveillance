package com.aegis.surveillance

import org.junit.Assert.assertEquals
import org.junit.Test

class PtzPositionTest {

    @Test
    fun startsAtHome() {
        assertEquals(PtzPosition.HOME_PAN_DEG, PtzPosition.panDeg, 0.001f)
        assertEquals(PtzPosition.HOME_TILT_DEG, PtzPosition.tiltDeg, 0.001f)
    }

    @Test
    fun recordsAManualMoveSoTrackingDoesNotWorkFromAStaleBase() {
        PtzPosition.record(120f, 70f)
        assertEquals(120f, PtzPosition.panDeg, 0.001f)
        assertEquals(70f, PtzPosition.tiltDeg, 0.001f)
    }

    @Test
    fun recordHomeRestoresTheCalibratedPosition() {
        PtzPosition.record(140f, 60f)
        PtzPosition.recordHome()
        assertEquals(PtzPosition.HOME_PAN_DEG, PtzPosition.panDeg, 0.001f)
        assertEquals(PtzPosition.HOME_TILT_DEG, PtzPosition.tiltDeg, 0.001f)
    }
}
