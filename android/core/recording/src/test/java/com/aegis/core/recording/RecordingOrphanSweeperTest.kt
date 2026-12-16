package com.aegis.core.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class RecordingOrphanSweeperTest {

    @get:Rule
    val folder = TemporaryFolder()

    private fun file(name: String, ageMs: Long = HOUR): File {
        val f = folder.newFile(name)
        f.writeBytes(ByteArray(1024))
        f.setLastModified(System.currentTimeMillis() - ageMs)
        return f
    }

    @Test
    fun deletesFileTheDatabaseNeverIndexed() {
        val dir = folder.root
        val stray = file("stray.mp4")
        val result = RecordingOrphanSweeper().sweep(dir, knownPaths = emptySet())

        assertEquals(1, result.deleted)
        assertTrue("orphan should be gone", !stray.exists())
    }

    @Test
    fun keepsFilesThatAreIndexed() {
        val dir = folder.root
        val known = file("known.mp4")
        val result = RecordingOrphanSweeper().sweep(dir, knownPaths = setOf(known.absolutePath))

        assertEquals(0, result.deleted)
        assertTrue("indexed file must survive", known.exists())
    }

    @Test
    fun keepsIndexedFileEvenWhenRecentPathListIsIncomplete() {
        val dir = folder.root
        val oldSegment = file("11111111-1111-4111-8111-111111111111.mp4")
        val result = RecordingOrphanSweeper().sweep(
            directory = dir,
            indexedSegmentIds = { ids ->
                // Simulates a database lookup independent of the worker's old 5000-path prefetch.
                ids.filter { it == oldSegment.nameWithoutExtension }
            }
        )

        assertEquals(0, result.deleted)
        assertTrue("an indexed old segment is not an orphan", oldSegment.exists())
    }

    @Test
    fun deletesTrulyUnknownFileWhenDatabaseLookupReturnsNoRows() {
        val dir = folder.root
        val stray = file("unknown.mp4")
        val result = RecordingOrphanSweeper().sweep(
            directory = dir,
            indexedSegmentIds = { emptyList() }
        )

        assertEquals(1, result.deleted)
        assertTrue(!stray.exists())
    }

    @Test
    fun keepsAFileYoungEnoughToStillBeWritten() {
        // The active segment has no row yet; deleting it would destroy an in-flight recording.
        val dir = folder.root
        val fresh = file("in-progress.mp4", ageMs = 0)
        val result = RecordingOrphanSweeper(graceMs = HOUR).sweep(dir, knownPaths = emptySet())

        assertEquals(0, result.deleted)
        assertTrue("in-flight file must survive", fresh.exists())
    }

    @Test
    fun ignoresNonMp4Files() {
        val dir = folder.root
        val sidecar = file("notes.json")
        RecordingOrphanSweeper().sweep(dir, knownPaths = emptySet())
        assertTrue("only recordings are considered", sidecar.exists())
    }

    @Test
    fun missingDirectoryIsNotAnError() {
        val result = RecordingOrphanSweeper().sweep(File(folder.root, "absent"), emptySet())
        assertEquals(0, result.scanned)
    }

    @Test
    fun reportsFreedBytes() {
        val dir = folder.root
        file("a.mp4")
        file("b.mp4")
        val result = RecordingOrphanSweeper().sweep(dir, knownPaths = emptySet())

        assertEquals(2, result.deleted)
        assertEquals(2048L, result.freedBytes)
    }

    @Test
    fun respectsThePerRunCap() {
        val dir = folder.root
        repeat(5) { file("orphan-$it.mp4") }
        val result = RecordingOrphanSweeper(maxDeletions = 2).sweep(dir, knownPaths = emptySet())

        assertEquals(2, result.deleted)
        assertEquals(3, dir.listFiles { f -> f.extension == "mp4" }!!.size)
    }

    private companion object {
        const val HOUR = 60L * 60L * 1000L
    }
}
