package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DetectionTrackerTest {

    private fun box(
        label: String = "person",
        confidence: Float = 0.8f,
        left: Float, top: Float, right: Float, bottom: Float
    ) = ObjectDetection(label, confidence, left, top, right, bottom)

    private val tracker = DetectionTracker(minIou = 0.30f, maxMissMs = 3_000)

    @Test
    fun iouIsOneForIdenticalBoxes() {
        val a = box(left = 0.1f, top = 0.1f, right = 0.5f, bottom = 0.5f)
        assertEquals(1.0f, DetectionTracker.iou(a, a), 0.001f)
    }

    @Test
    fun iouIsZeroForDisjointBoxes() {
        val a = box(left = 0.0f, top = 0.0f, right = 0.2f, bottom = 0.2f)
        val b = box(left = 0.6f, top = 0.6f, right = 0.9f, bottom = 0.9f)
        assertEquals(0.0f, DetectionTracker.iou(a, b), 0.001f)
    }

    @Test
    fun iouHandlesZeroAreaBoxes() {
        val point = box(left = 0.5f, top = 0.5f, right = 0.5f, bottom = 0.5f)
        assertEquals(0.0f, DetectionTracker.iou(point, point), 0.001f)
    }

    @Test
    fun startsFollowingTheFirstSubject() {
        val first = box(left = 0.1f, top = 0.1f, right = 0.4f, bottom = 0.6f)
        val chosen = tracker.update(0, listOf(first))
        assertEquals(first, chosen)
        assertEquals(first, tracker.current())
    }

    @Test
    fun keepsFollowingTheSameSubjectWhenANewcomerIsMoreConfident() {
        // This is the behaviour the tracker exists for: a second person walking in must not steal
        // the mount just because their box scores higher.
        val subject = box(confidence = 0.55f, left = 0.1f, top = 0.2f, right = 0.3f, bottom = 0.7f)
        tracker.update(0, listOf(subject))

        val moved = subject.copy(left = 0.12f, right = 0.32f, confidence = 0.52f)
        val newcomer = box(confidence = 0.95f, left = 0.65f, top = 0.2f, right = 0.85f, bottom = 0.7f)
        val chosen = tracker.update(500, listOf(newcomer, moved))

        assertNotNull(chosen)
        assertTrue("should keep the original subject", chosen!!.left < 0.2f)
    }

    @Test
    fun toleratesABriefGapWithoutReplacingTheSubject() {
        val subject = box(left = 0.2f, top = 0.2f, right = 0.4f, bottom = 0.6f)
        tracker.update(0, listOf(subject))

        // Detector returns nothing for one frame; the subject has not left.
        assertNull(tracker.update(500, emptyList()))
        assertEquals(subject, tracker.current())

        val moved = subject.copy(left = 0.21f, right = 0.41f)
        assertEquals(moved, tracker.update(1000, listOf(moved)))
    }

    @Test
    fun adoptsANewSubjectAfterTheOldOneIsGone() {
        val subject = box(left = 0.1f, top = 0.1f, right = 0.3f, bottom = 0.5f)
        tracker.update(0, listOf(subject))

        // Nothing for longer than the miss window.
        tracker.update(4000, emptyList())
        assertNull(tracker.current())

        val replacement = box(label = "dog", left = 0.6f, top = 0.3f, right = 0.8f, bottom = 0.7f)
        assertEquals(replacement, tracker.update(4500, listOf(replacement)))
    }

    @Test
    fun keepsTheOriginalClassAcrossAMomentaryReclassification() {
        val subject = box(label = "person", confidence = 0.6f, left = 0.2f, top = 0.2f, right = 0.4f, bottom = 0.7f)
        tracker.update(0, listOf(subject))

        val reclassified = subject.copy(label = "car", confidence = 0.7f)
        val chosen = tracker.update(500, listOf(reclassified))
        assertEquals("person", chosen!!.label)
    }

    @Test
    fun resetForgetsTheSubject() {
        tracker.update(0, listOf(box(left = 0.1f, top = 0.1f, right = 0.3f, bottom = 0.5f)))
        tracker.reset()
        assertNull(tracker.current())
    }

    @Test
    fun twoNearbySubjectsAreNotConfused() {
        // Boxes that merely touch should not be treated as the same subject.
        val a = box(left = 0.0f, top = 0.0f, right = 0.30f, bottom = 0.5f)
        val b = box(left = 0.32f, top = 0.0f, right = 0.62f, bottom = 0.5f)
        tracker.update(0, listOf(a))
        val chosen = tracker.update(500, listOf(b))
        // No overlap above threshold, and the gap is short: hold rather than jump.
        assertNull(chosen)
        assertEquals(a, tracker.current())
    }
}
