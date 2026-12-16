package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MotionAnalyzerTest {

    @Test
    fun firstFrameHasNoBaseline() {
        val analyzer = MotionAnalyzer()
        val frame = ByteArray(64 * 48) { 10 }
        assertNull(analyzer.analyze(frame, 64, 48, 64, 1))
    }

    @Test
    fun identicalFramesScoreZero() {
        val analyzer = MotionAnalyzer()
        val frame = ByteArray(64 * 48) { 42 }
        assertNull(analyzer.analyze(frame, 64, 48, 64, 1))
        val score = analyzer.analyze(frame.copyOf(), 64, 48, 64, 1)
        assertEquals(0.0, score!!, 1e-9)
    }

    @Test
    fun fullContrastChangeScoresOne() {
        val analyzer = MotionAnalyzer()
        val dark = ByteArray(64 * 48) { 0 }
        val bright = ByteArray(64 * 48) { 255.toByte() }
        assertNull(analyzer.analyze(dark, 64, 48, 64, 1))
        val score = analyzer.analyze(bright, 64, 48, 64, 1)
        assertEquals(1.0, score!!, 1e-9)
        assertTrue(score >= MotionAnalyzer.MOTION_THRESHOLD)
    }

    @Test
    fun partialChangeIsProportional() {
        val analyzer = MotionAnalyzer()
        val base = ByteArray(64 * 48) { 0 }
        assertNull(analyzer.analyze(base, 64, 48, 64, 1))

        // Change only the top half of every row.
        val changed = base.copyOf()
        for (row in 0 until 48) {
            for (column in 0 until 32) {
                changed[row * 64 + column] = 51 // 51/255 = 0.2
            }
        }
        val score = analyzer.analyze(changed, 64, 48, 64, 1)!!
        assertEquals(0.1, score, 1e-6) // half the pixels changed by 0.2
    }

    @Test
    fun resetForgetsBaseline() {
        val analyzer = MotionAnalyzer()
        val frame = ByteArray(64 * 48) { 7 }
        analyzer.analyze(frame, 64, 48, 64, 1)
        analyzer.reset()
        assertNull(analyzer.analyze(frame, 64, 48, 64, 1))
    }

    @Test
    fun honoursRowAndPixelStride() {
        val analyzer = MotionAnalyzer(gridWidth = 2, gridHeight = 2)
        // 2x2 image padded to rowStride 4, 2 bytes per pixel.
        val first = byteArrayOf(
            0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0
        )
        assertNull(analyzer.analyze(first, 2, 2, 4, 2))

        val second = byteArrayOf(
            0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0
        )
        assertEquals(0.0, analyzer.analyze(second, 2, 2, 4, 2)!!, 1e-9)
    }
}
