package com.mehzsolution.businessconnector.rules

/** What the outbox needs to know about one waiting entry to decide what comes next. */
interface Waiting {
    /** The record this is about, such as "customer:<id>". */
    val record: String
    val op: String
    val creates: Boolean

    /** Records that must exist on the server first. They hold this entry back only while their creation waits. */
    val needs: Set<String>

    /** Records whose entries must all be done first, such as the mark "accepted" before the invoice. */
    val after: Set<String>
    val parked: Boolean

    /** It was sent and no clear answer came, so the server may have it. */
    val maybeArrived: Boolean
    val notBefore: Long

    /** Why it is parked. */
    val code: String
}

object Op {
    const val SAVE = "save"
    const val REMOVE = "remove"
    const val FILE = "file"
    const val MARK = "mark"
    const val OTHER = "other"
}

sealed interface Outcome {
    data object Saved : Outcome

    /** `everything`: nothing else has a chance now, so the whole outbox waits. */
    data class Later(val everything: Boolean, val maybeArrived: Boolean) : Outcome

    data class NeedsOwner(val code: String) : Outcome
}

object Outbox {
    private const val FIRST_PAUSE = 5_000L
    private const val LONGEST_PAUSE = 15 * 60_000L

    /** The first entry that can be sent now. Entries about one record keep their order. */
    fun <T : Waiting> next(inOrder: List<T>, now: Long): T? = inOrder.withIndex().firstOrNull { (at, entry) ->
        !entry.parked && entry.notBefore <= now && before(inOrder, at).isEmpty()
    }?.value

    /** The places of all entries that must be done before the one at this place. */
    private fun before(inOrder: List<Waiting>, at: Int): List<Int> {
        val entry = inOrder[at]
        return inOrder.indices.filter { other ->
            val it = inOrder[other]
            (other < at && (it.record == entry.record || it.record in entry.after)) ||
                (it.creates && it.record != entry.record && it.record in entry.needs)
        }
    }

    /**
     * When it is worth looking again; null when only the owner can help. An entry behind a parked one waits for the
     * owner too, and one behind a pause waits for the end of that pause.
     */
    fun nextTime(inOrder: List<Waiting>): Long? {
        val known = mutableMapOf<Int, Long?>()
        fun time(at: Int): Long? {
            if (at in known) return known[at]
            known[at] = null // also the answer for entries that wait for each other
            if (inOrder[at].parked) return null
            val earlier = before(inOrder, at).map { time(it) ?: return null }
            return (earlier + inOrder[at].notBefore).max().also { known[at] = it }
        }
        return inOrder.indices.mapNotNull(::time).minOrNull()
    }

    /** `status` is null when no answer came. */
    fun outcome(status: Int?, code: String, op: String): Outcome = when {
        status == null -> Outcome.Later(everything = true, maybeArrived = true)
        status in 200..299 -> Outcome.Saved
        // Removing what is not there any more is what the owner wanted.
        op == Op.REMOVE && (status == 404 || status == 410) -> Outcome.Saved
        status == 429 -> Outcome.Later(everything = true, maybeArrived = false)
        code == "uploads_paused" -> Outcome.Later(everything = false, maybeArrived = false)
        // A file that arrived damaged is sent again; the content on this phone was checked before.
        code == "broken_upload" -> Outcome.Later(everything = false, maybeArrived = false)
        status >= 500 || status == 408 -> Outcome.Later(everything = false, maybeArrived = true)
        else -> Outcome.NeedsOwner(code.ifEmpty { "http_$status" })
    }

    fun pause(tries: Int): Long = (FIRST_PAUSE shl tries.coerceIn(0, 10)).coerceAtMost(LONGEST_PAUSE)

    sealed interface Place<out T> {
        /** `again`: it was parked because of its content, and with the new content it has a chance. */
        data class Into<T>(val entry: T, val again: Boolean) : Place<T>

        data object AtTheEnd : Place<Nothing>
    }

    /**
     * Where a newer edit of the same record goes. It replaces the body of the last entry while that one waits. An
     * entry that may have reached the server keeps its body, because only the same words make a repeat harmless.
     */
    fun <T : Waiting> placeFor(sameRecord: List<T>): Place<T> {
        val last = sameRecord.lastOrNull()
        return if (last == null || last.op != Op.SAVE || last.maybeArrived) {
            Place.AtTheEnd
        } else {
            Place.Into(last, again = last.parked && last.code !in TWO_VERSIONS)
        }
    }

    /** These stay parked until the owner chose between the two versions. */
    val TWO_VERSIONS = setOf("changed_elsewhere", "removed_elsewhere")

    data class Removal<T>(val drop: List<T>, val send: Boolean)

    /**
     * Removing a record: what waits about it is not needed any more, and a record that never left needs no word. A
     * refused one may be there: its first answer can have been lost before another device changed it.
     */
    fun <T : Waiting> removal(sameRecord: List<T>): Removal<T> {
        val drop = sameRecord.filter { !it.maybeArrived }
        return Removal(drop, send = drop.none { it.creates && !it.parked })
    }

    /**
     * The edits behind a refused one, when they carry its content on: the newest takes its place. Otherwise the owner
     * could repair the content but never get the refused words out of the way.
     */
    fun <T : Waiting> newerThan(refused: T, behind: List<T>): T? =
        behind.lastOrNull()?.takeIf { refused.op == Op.SAVE && behind.all { it.op == Op.SAVE } }
}
