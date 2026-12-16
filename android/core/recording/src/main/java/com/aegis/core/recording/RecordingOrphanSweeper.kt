package com.aegis.core.recording

import java.io.File

/** Outcome of one orphan sweep, reported so callers can log something meaningful. */
data class OrphanSweepResult(
    val scanned: Int,
    val deleted: Int,
    val freedBytes: Long
)

/**
 * Removes recording files the database does not know about.
 *
 * A segment file is written first and indexed second. If the process dies between the two - a
 * crash, a force-stop, the user clearing data mid-recording - the file is left behind with no
 * segment row. Retention only considers indexed segments, so such a file is never uploaded and
 * never deleted: it simply occupies storage forever.
 *
 * The rules are deliberately conservative:
 *
 *  - only files inside the recording directory are touched;
 *  - only `*.mp4` files are considered;
 *  - a file is kept if any known segment path refers to it or its segment ID is indexed;
 *  - a file modified within [graceMs] is kept, because it may be the segment being written now.
 */
class RecordingOrphanSweeper(
    private val graceMs: Long = DEFAULT_GRACE_MS,
    private val maxDeletions: Int = DEFAULT_MAX_DELETIONS
) {

    fun sweep(
        directory: File,
        knownPaths: Set<String> = emptySet(),
        nowMs: Long = System.currentTimeMillis(),
        indexedSegmentIds: ((List<String>) -> List<String>)? = null
    ): OrphanSweepResult {
        if (!directory.isDirectory) return OrphanSweepResult(0, 0, 0)

        val knownFiles = knownPaths.mapNotNull { path ->
            runCatching { File(path).canonicalFile }.getOrNull()
        }.toSet()

        val candidates = directory.listFiles { file -> file.isFile && file.extension.equals("mp4", true) }
            ?: return OrphanSweepResult(0, 0, 0)
        val agedCandidates = candidates.filter { nowMs - it.lastModified() >= graceMs }
        val indexedFiles = mutableSetOf<String>()
        if (indexedSegmentIds != null) {
            agedCandidates.map { it.nameWithoutExtension }
                .chunked(ID_LOOKUP_BATCH_SIZE)
                .forEach { ids -> indexedFiles += indexedSegmentIds(ids).toSet() }
        }

        var deleted = 0
        var freed = 0L
        for (file in candidates) {
            if (deleted >= maxDeletions) break
            // A file that is still being written must never be removed.
            if (nowMs - file.lastModified() < graceMs) continue
            val canonical = runCatching { file.canonicalFile }.getOrNull() ?: continue
            if (canonical in knownFiles) continue
            // A limited knownPaths set is not proof that an older row is absent. When a database
            // lookup is supplied, an exact segment-ID match always wins over orphan cleanup.
            if (file.nameWithoutExtension in indexedFiles) continue

            val size = file.length()
            if (file.delete()) {
                deleted++
                freed += size
            }
        }
        return OrphanSweepResult(scanned = candidates.size, deleted = deleted, freedBytes = freed)
    }

    companion object {
        /** Long enough to cover a full segment plus finalisation and hashing. */
        const val DEFAULT_GRACE_MS = 10L * 60L * 1000L
        private const val DEFAULT_MAX_DELETIONS = 200
        private const val ID_LOOKUP_BATCH_SIZE = 500
    }
}
