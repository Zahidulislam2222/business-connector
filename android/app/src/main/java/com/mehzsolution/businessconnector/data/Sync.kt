package com.mehzsolution.businessconnector.data

import android.database.sqlite.SQLiteDiskIOException
import android.database.sqlite.SQLiteFullException
import androidx.room.withTransaction
import com.mehzsolution.businessconnector.net.Api
import com.mehzsolution.businessconnector.net.Reply
import com.mehzsolution.businessconnector.net.SignedOut
import com.mehzsolution.businessconnector.net.UpdateNeeded
import com.mehzsolution.businessconnector.net.Vault
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.CaptureState
import com.mehzsolution.businessconnector.rules.Change
import com.mehzsolution.businessconnector.rules.Changes
import com.mehzsolution.businessconnector.rules.ClaudeRequests
import com.mehzsolution.businessconnector.rules.Config
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Held
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.rules.LostMark
import com.mehzsolution.businessconnector.rules.Me
import com.mehzsolution.businessconnector.rules.Message
import com.mehzsolution.businessconnector.rules.Op
import com.mehzsolution.businessconnector.rules.Outbox
import com.mehzsolution.businessconnector.rules.Outcome
import com.mehzsolution.businessconnector.rules.Restore
import com.mehzsolution.businessconnector.rules.RestoreState
import com.mehzsolution.businessconnector.rules.SendBack
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.rules.hex
import com.mehzsolution.businessconnector.rules.sha256
import com.mehzsolution.businessconnector.rules.wire
import java.io.IOException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject

/** What the line at the top of every screen tells. */
data class SyncStatus(
    val working: Boolean = false,
    val noSignal: Boolean = false,
    val updateNeeded: Boolean = false,
    val uploadsPaused: Boolean = false,
)

/** Sends the outbox in order, then loads what changed. One run at a time. */
class Sync(
    private val store: Store,
    private val api: Api,
    private val vault: Vault,
    private val now: () -> Long = System::currentTimeMillis,
    /** Finds out whose copy this is before the first sync after a sign-in. */
    private val account: Account? = null,
) {
    private val records = store.db.records()
    private val outbox = store.db.outbox()
    private val notes = store.db.notes()
    private val running = account?.running ?: Mutex()
    private val state = MutableStateFlow(SyncStatus())

    /** False after each start of the app and each sign-in: the server may have been put back from a backup since. */
    private var generationKnown = false
    val status: StateFlow<SyncStatus> = state.asStateFlow()

    /**
     * True when nothing is left that a later try could send. `quick` skips the small answers, for the short
     * questions while something is being made. After "update needed" only `opened` asks again: a new start of the app,
     * or its next opening.
     */
    suspend fun run(quick: Boolean = false, opened: Boolean = false): Boolean = running.withLock {
        if (vault.session == null || (state.value.updateNeeded && !opened)) return true
        state.value = state.value.copy(working = true, uploadsPaused = false)
        try {
            if (vault.session?.checked != true) {
                generationKnown = false
                account?.check()
            }
            if (vault.session?.checked == true) {
                // A restore ends all sign-ins. What waits here was made on versions from before it, and the same
                // number can stand for something else now, so nothing is sent until both copies were compared.
                val first = !generationKnown
                if (first) {
                    pull()
                    generationKnown = true
                }
                if (!first || outbox.all().isNotEmpty()) {
                    sendAll()
                    pull()
                }
                if (offerMarks()) sendAll()
                store.forgetFoundDetails()
                if (!quick) lookAround()
                store.put(Values.SYNCED_AT, now().toString())
            }
            state.value = state.value.copy(noSignal = false, updateNeeded = false)
        } catch (_: SignedOut) {
            // The screens watch the vault and offer the sign-in.
        } catch (_: UpdateNeeded) {
            state.value = state.value.copy(updateNeeded = true)
        } catch (_: IOException) {
            state.value = state.value.copy(noSignal = vault.session != null)
        } catch (_: SQLiteFullException) {
            return false // Everything is still here. The screens say that the storage is low.
        } catch (_: SQLiteDiskIOException) {
            return false
        } finally {
            state.value = state.value.copy(working = false)
        }
        val session = vault.session
        when {
            session == null || state.value.updateNeeded -> true
            !session.checked -> account?.otherBusiness?.value != null // then the owner decides
            else -> Outbox.nextTime(outbox.all()) == null
        }
    }

    /** The owner asked or the signal came back: pauses end now. */
    suspend fun endPauses() = store.db.withTransaction {
        outbox.all().filter { !it.parked && it.notBefore > 0 }.forEach { outbox.update(it.copy(notBefore = 0)) }
    }

    // Out

    private suspend fun sendAll() {
        while (true) {
            // From here on the server may have it, also when this app is stopped in the next moment. Read and marked
            // in one step, so that an edit comes either before it and is sent, or after it and waits behind it.
            val entry = store.db.withTransaction {
                Outbox.next(outbox.all(), now())?.also { outbox.update(it.copy(maybeArrived = true)) }
            } ?: return
            val answer = try {
                understood(entry, send(entry))
            } catch (problem: IOException) {
                settle(entry, null)
                throw problem
            } catch (problem: SignedOut) {
                notSent(entry)
                throw problem
            } catch (problem: UpdateNeeded) {
                notSent(entry)
                throw problem
            }
            val outcome = settle(entry, answer)
            if (outcome is Outcome.Later && outcome.everything) throw IOException("the server asked for a pause")
        }
    }

    /** An answer that this app cannot read is like one that got lost: the entry stays and is sent again later. */
    private fun understood(entry: Entry, answer: Reply): Reply {
        if (!answer.ok) return answer
        val kind = Kind.of(entry.gives)
        return try {
            when {
                kind != null -> kind.read(answer.text)
                entry.gives == Values.RESTORE -> answer.read<RestoreState>()
            }
            answer
        } catch (_: IllegalArgumentException) {
            Reply(NOT_UNDERSTOOD, "")
        } catch (_: IOException) {
            Reply(NOT_UNDERSTOOD, "")
        }
    }

    private suspend fun notSent(entry: Entry) = store.db.withTransaction {
        outbox.find(entry.seq)?.let { outbox.update(it.copy(maybeArrived = entry.maybeArrived)) }
    }

    private suspend fun send(entry: Entry): Reply {
        if (entry.op != Op.FILE) return api.call(entry.method, entry.path, entry.withVersion())
        val row = store.file(entry.record.substringAfter(":"))
        val file = row?.let { store.files.note(it.name) }
        // A damaged file would be refused again and again, so it is looked at here first.
        if (file == null || !file.exists() || hex(sha256(file.readBytes())) != row.sha256) {
            return Reply(FILE_GONE, """{"error":"file_missing","message":""}""")
        }
        return api.upload(row.id, file, if (row.kind == "voice") "audio/mp4" else "image/jpeg", row.sha256)
    }

    private fun Entry.withVersion(): String? {
        val text = body ?: return null
        val version = base ?: return text
        return JsonObject(wire.parseToJsonElement(text).jsonObject + ("version" to JsonPrimitive(version))).toString()
    }

    private suspend fun settle(entry: Entry, answer: Reply?): Outcome {
        val problem = answer?.takeIf { !it.ok }?.problem
        val outcome = Outbox.outcome(answer?.status, problem?.error.orEmpty(), entry.op)
        store.db.withTransaction {
            val current = outbox.find(entry.seq) ?: entry
            when (outcome) {
                Outcome.Saved -> saved(entry, answer?.takeIf { it.ok })
                is Outcome.Later -> outbox.update(
                    current.copy(
                        maybeArrived = entry.maybeArrived || outcome.maybeArrived,
                        tries = entry.tries + 1,
                        notBefore = now() + Outbox.pause(entry.tries),
                    ),
                )
                is Outcome.NeedsOwner -> refused(
                    current.copy(
                        parked = true,
                        maybeArrived = false,
                        code = outcome.code,
                        words = problem?.message.orEmpty(),
                        theirs = problem?.current?.let { wire.encodeToString(it) },
                    ),
                )
            }
        }
        if (problem?.error == "uploads_paused") state.value = state.value.copy(uploadsPaused = true)
        return outcome
    }

    private suspend fun refused(entry: Entry) {
        val behind = outbox.about(entry.record).filter { it.seq > entry.seq }
        val newest = Outbox.newerThan(entry, behind) ?: return outbox.update(entry)
        behind.forEach { outbox.remove(it.seq) }
        val now = entry.copy(body = newest.body, needs = newest.needs)
        // Other content gets a chance of its own. Two versions still need the owner.
        outbox.update(if (entry.code in Outbox.TWO_VERSIONS) now else with(store) { now.ready() })
    }

    private suspend fun saved(entry: Entry, answer: Reply?) {
        outbox.remove(entry.seq)
        val (word, id) = entry.record.split(":", limit = 2)
        var version: Int? = null
        if (entry.op == Op.REMOVE) records.remove(store.copyInUse(), word, id)
        if (entry.op == Op.FILE) store.file(id)?.let { notes.putFile(it.copy(sent = true)) }
        if (entry.gives == Values.RESTORE && answer != null) store.put(Values.RESTORE, answer.text)
        Kind.of(entry.gives)?.let { kind ->
            val record = kind.read(checkNotNull(answer).text)
            version = record.version
            store.putServer(store.copyInUse(), record, Held.ANSWERED)
        }
        val left = outbox.about(entry.record)
        if (left.isEmpty()) {
            records.removeMine(word, id)
        } else {
            // They were made on top of what was just saved.
            for (next in left) if (next.base != null) outbox.update(next.copy(base = version ?: next.base))
        }
    }

    // In

    private suspend fun pull() {
        val known = store.value(Values.GENERATION)?.toInt()
        if (known == null) {
            loadNewCopy(null)
            return
        }
        while (true) {
            // The server's own word for a place. It is only handed back, never compared.
            val page = page(store.value(Values.CURSOR)?.toLong() ?: 0, known)
            if (page.reload || page.generation != known) {
                loadNewCopy(known)
                return
            }
            store.db.withTransaction {
                take(store.copyInUse(), page.changes)
                store.put(Values.CURSOR, page.cursor.toString())
            }
            tidyFiles()
            if (!page.more) return
        }
    }

    private suspend fun page(after: Long, generation: Int?): Changes {
        val query = buildMap {
            put("after", after.toString())
            if (generation != null) put("generation", generation.toString())
        }
        val answer = api.get("/changes", query)
        if (!answer.ok) throw IOException("no changes: ${answer.status}")
        return answer.read()
    }

    private suspend fun take(copy: Int, changes: List<Change>) {
        for (change in changes) {
            val record = change.record()
            if (change.removed || record == null) {
                if (change.kind == Kind.CAPTURE.word) forgetFilesOf(change.id)
                records.remove(copy, change.kind, change.id)
            } else {
                store.putServer(copy, record, change.change)
            }
        }
    }

    private suspend fun forgetFilesOf(capture: String) {
        val old = store.server(Kind.CAPTURE, capture) as? Capture ?: return
        // A note that waits here with an edit of its own keeps its files.
        if (records.findMine(Kind.CAPTURE.word, capture) != null) return
        (listOfNotNull(old.voiceId) + old.photoIds).forEach { store.dropFile(it) }
    }

    /**
     * Everything again, beside the copy in use. Only when all of it is here, the new copy takes the place of the old
     * one, and after a restore the server gets back what it lost.
     */
    private suspend fun loadNewCopy(known: Int?, again: Boolean = true) {
        val old = store.copyInUse()
        val new = 1 - old
        records.clear(new)
        var cursor = 0L
        var generation: Int? = null
        var last: Changes
        do {
            last = page(cursor, generation)
            if (last.reload) {
                // The first load took too long, or a restore came in between: from the start, once.
                if (again) return loadNewCopy(known, again = false)
                throw IOException("the server started again while loading")
            }
            generation = last.generation
            store.db.withTransaction { take(new, last.changes) }
            cursor = last.cursor
        } while (last.more)
        val restored = last.restoredCounter
        store.db.withTransaction {
            val lost = if (known != null && known != generation && restored != null) {
                val held = records.all(old).mapNotNull { row -> row.read()?.let { Held(it, row.change) } }
                val there = records.all(new).mapNotNull { row -> row.read()?.let { Held(it, row.change) } }
                    .associateBy { it.record.id }
                Restore.lostDetails(held, there, restored)?.let {
                    store.put(Values.LOST_DETAILS, wire.encodeToString(it))
                }
                Restore.compare(held, there, restored)
            } else {
                emptyList()
            }
            store.put(Values.COPY, new.toString())
            store.put(Values.CURSOR, cursor.toString())
            store.put(Values.GENERATION, last.generation.toString())
            records.clear(old)
            lost.forEach { sendBack(it) }
        }
        tidyFiles()
        if (outbox.all().isNotEmpty()) sendAll()
    }

    private fun RecordRow.read(): Kept? = Kind.of(kind)?.read(body)

    private suspend fun sendBack(item: SendBack) {
        val key = Kind.of(item.record).key(item.record.id)
        val about = outbox.about(key)
        if (about.any { it.op == Op.REMOVE }) return // the owner removed it here meanwhile
        when (item) {
            is SendBack.AsNew ->
                if (item.record is Capture) {
                    if (about.isEmpty()) store.sendCaptureAgain(item.record as Capture)
                } else {
                    store.sendAgain(item.record, base = 0)
                }
            is SendBack.AsChange -> store.sendAgain(item.record, item.base)
            // No version of the server is 0, so it answers with its own copy and both are shown.
            is SendBack.AsConflict -> store.sendAgain(item.record, base = 0)
            is SendBack.AsCredit -> if (about.isEmpty()) store.creditAgain(item.record)
            is SendBack.AsLostDocument -> {
                val body = wire.encodeToString(Restore.lostDocument(item.record))
                addClaim("restore:${item.record.id}", "/restore/documents", body)
                item.mark?.let { mark ->
                    store.put(Values.LOST_MARKS, wire.encodeToString(lostMarks() + (item.record.id to mark)))
                }
            }
            is SendBack.AsLostMark -> claimMark(item.record.id, item.mark)
            is SendBack.AsAiSwitch -> store.switchAiAgain(item.record)
        }
    }

    private suspend fun claimMark(document: String, mark: String) =
        addClaim("restore:$document:mark", "/restore/marks", wire.encodeToString(LostMark(document, mark)))

    private suspend fun lostMarks(): Map<String, String> = store.valueAs(Values.LOST_MARKS) ?: emptyMap()

    /** A mark can be offered only when its document is on the server again. True when there is one to send. */
    private suspend fun offerMarks(): Boolean {
        val marks = lostMarks()
        if (marks.isEmpty()) return false
        return store.db.withTransaction {
            val back = marks.keys.mapNotNull { store.server(Kind.DOCUMENT, it) as? Document }
                .filter { it.state != States.DRAFT }
            back.filter { it.state == States.ISSUED }.forEach { claimMark(it.id, marks.getValue(it.id)) }
            store.put(Values.LOST_MARKS, wire.encodeToString(marks - back.map { it.id }.toSet()))
            back.isNotEmpty()
        }
    }

    private suspend fun addClaim(record: String, path: String, body: String) {
        outbox.add(
            Entry(
                record = record, op = Op.OTHER, method = "POST", path = path, body = body, base = null,
                gives = Values.RESTORE,
            ),
        )
    }

    /** Files go when their note is answered. When the server misses one that is still here, it is sent again. */
    private suspend fun tidyFiles() {
        val here = notes.files().associateBy { it.id }
        if (here.isEmpty()) return
        val waiting = outbox.all().map { it.record }.toSet()
        for (row in records.all(store.copyInUse())) {
            if (row.kind != Kind.CAPTURE.word || Kind.CAPTURE.key(row.id) in waiting) continue
            val capture = row.read() as Capture
            val named = (listOfNotNull(capture.voiceId) + capture.photoIds).mapNotNull(here::get)
            when (capture.state) {
                CaptureState.DRAFTED, CaptureState.KEPT ->
                    named.filter { it.sent && "file:${it.id}" !in waiting }.forEach { store.dropFile(it.id) }
                CaptureState.UPLOADING -> store.db.withTransaction {
                    named.filter { it.id in capture.missingFiles && it.sent }.forEach { store.uploadAgain(it.id) }
                }
            }
        }
    }

    // The small answers that are kept to show them without a signal

    private suspend fun lookAround() {
        keep<Config>(Values.CONFIG, "/config")
        keep<Me>(Values.ME, "/me")
        keep<ClaudeRequests>(Values.REQUESTS, "/requests")
        keep<RestoreState>(Values.RESTORE, "/restore")
    }

    private suspend inline fun <reified T> keep(name: String, path: String) {
        val answer = api.get(path)
        if (!answer.ok) return
        answer.read<T>() // an answer that this app cannot read is not kept
        store.put(name, answer.text)
    }

    /** Something is being made on the server, and an open app should soon ask again. */
    suspend fun waitsForServer(): Boolean = records.all(store.copyInUse()).any { row ->
        when (val record = if (row.kind in SLOW_KINDS) row.read() else null) {
            is Capture -> record.state == CaptureState.WORKING
            is Document -> record.state != States.DRAFT && record.pdfId == null
            is Message -> record.state == "writing"
            else -> false
        }
    }

    private companion object {
        const val FILE_GONE = 410
        const val NOT_UNDERSTOOD = 502
        val SLOW_KINDS = setOf(Kind.CAPTURE.word, Kind.DOCUMENT.word, Kind.MESSAGE.word)
    }
}
