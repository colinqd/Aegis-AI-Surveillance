package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class DetectionPolicyTest {

    private fun detection(
        label: String = "person",
        confidence: Float,
        left: Float = 0.3f,
        top: Float = 0.3f,
        right: Float = 0.7f,
        bottom: Float = 0.8f
    ) = ObjectDetection(label, confidence, left, top, right, bottom)

    @Test
    fun picksTheMostConfidentPerson() {
        val chosen = DetectionPolicy.selectPrimary(
            listOf(detection(confidence = 0.55f), detection(confidence = 0.91f))
        )
        assertEquals(0.91f, chosen!!.confidence, 0.001f)
    }

    @Test
    fun ignoresLabelsWeDoNotTrack() {
        // The tracked set is person, dog, cat and car; anything else must not raise an event.
        assertNull(
            DetectionPolicy.selectPrimary(listOf(detection(label = "giraffe", confidence = 0.95f)))
        )
        assertNull(
            DetectionPolicy.selectPrimary(listOf(detection(label = "umbrella", confidence = 0.90f)))
        )
    }

    @Test
    fun tracksTheFourWantedClasses() {
        for (label in listOf("person", "dog", "cat", "car")) {
            val chosen = DetectionPolicy.selectPrimary(
                listOf(detection(label = label, confidence = 0.9f))
            )
            assertNotNull("$label should be tracked", chosen)
            assertEquals(label, chosen!!.label)
        }
    }

    @Test
    fun ignoresLowConfidenceDetections() {
        assertNull(DetectionPolicy.selectPrimary(listOf(detection(confidence = 0.30f))))
        // The boundary itself is accepted.
        assertEquals(
            0.45f,
            DetectionPolicy.selectPrimary(
                listOf(detection(confidence = DetectionPolicy.MIN_CONFIDENCE))
            )!!.confidence,
            0.001f
        )
    }

    @Test
    fun ignoresTinyBoxesThatWouldOnlyMakeTheMountTwitch() {
        val speck = detection(confidence = 0.9f, left = 0.50f, top = 0.50f, right = 0.52f, bottom = 0.52f)
        assertNull(DetectionPolicy.selectPrimary(listOf(speck)))
    }

    @Test
    fun prefersAPersonOverAMoreConfidentVehicle() {
        // Rank is by class first: a confident car is not a substitute for the person asked for.
        val chosen = DetectionPolicy.selectPrimary(
            listOf(
                detection(label = "car", confidence = 0.99f),
                detection(label = "person", confidence = 0.60f)
            )
        )
        assertEquals("person", chosen!!.label)
    }

    @Test
    fun prefersAPersonOverAPet() {
        val chosen = DetectionPolicy.selectPrimary(
            listOf(
                detection(label = "dog", confidence = 0.95f),
                detection(label = "person", confidence = 0.50f)
            )
        )
        assertEquals("person", chosen!!.label)
    }

    @Test
    fun selectAllReturnsEveryTrackedObjectMostImportantFirst() {
        val all = DetectionPolicy.selectAll(
            listOf(
                detection(label = "car", confidence = 0.80f),
                detection(label = "dog", confidence = 0.70f),
                detection(label = "person", confidence = 0.60f),
                detection(label = "giraffe", confidence = 0.99f)
            )
        )
        assertEquals(listOf("person", "dog", "car"), all.map { it.label })
    }

    @Test
    fun reportsTheCentreAndAreaOfTheBox() {
        val box = detection(confidence = 0.8f, left = 0.2f, top = 0.4f, right = 0.6f, bottom = 0.8f)
        assertEquals(0.4, box.centreX, 0.0001)
        assertEquals(0.6, box.centreY, 0.0001)
        assertEquals(0.16f, box.area, 0.0001f)
    }

    @Test
    fun emptyInputSelectsNothing() {
        assertNull(DetectionPolicy.selectPrimary(emptyList()))
    }
}
