package com.mehzsolution.businessconnector.data

import androidx.room.withTransaction
import com.mehzsolution.businessconnector.media.Files
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.CaptureIn
import com.mehzsolution.businessconnector.rules.CaptureState
import com.mehzsolution.businessconnector.rules.Change
import com.mehzsolution.businessconnector.rules.CreditIn
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.rules.Details
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Held
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.MarkIn
import com.mehzsolution.businessconnector.rules.Message
import com.mehzsolution.businessconnector.rules.NewId
import com.mehzsolution.businessconnector.rules.Op
import com.mehzsolution.businessconnector.rules.Outbox
import com.mehzsolution.businessconnector.rules.Price
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.rules.Switch
import com.mehzsolution.businessconnector.rules.TaxRate
import com.mehzsolution.businessconnector.rules.afterMark
import com.mehzsolution.businessconnector.rules.details
import com.mehzsolution.businessconnector.rules.forSaving
import com.mehzsolution.businessconnector.rules.mergeDraft
import com.mehzsolution.businessconnector.rules.sameDraft
import com.mehzsolution.businessconnector.rules.wire
import com.mehzsolution.businessconnector.rules.with
import com.mehzsolution.businessconnector.rules.withKeptPrices
import com.mehzsolution.businessconnector.rules.withPreview
import java.time.Instant
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.withContext

/**
 * The copy on this phone and everything that still has to leave it. Screens read only from here. Every change is
 * written together with its outbox entry in one transaction, so that a stop at any moment loses nothing.
 */
class Store(
    internal val db: AppDatabase,
    val files: Files,
    /** Called after something was put into the outbox. */
    private val added: () -> Unit = {},
) {
    private val records = db.records()
    private val outbox = db.outbox()
    private val notes = db.notes()
    private val values = db.values()
    private val decoded = ConcurrentHashMap<String, Pair<String, Kept>>()

    // Reading

    @Suppress("UNCHECKED_CAST")
    private fun <T : Kept> read(kind: Kind, slot: String, id: String, body: String): T {
        val name = "$slot:${kind.word}:$id"
        decoded[name]?.let { (text, value) -> if (text == body) return value as T }
        return kind.read(body).also { decoded[name] = body to it } as T
    }

    /** Newest first; what waits on this phone comes before the rest. */
    fun <T : Kept> list(kind: Kind): Flow<List<Seen<T>>> =
        combine(records.watch(kind.word), records.watchMine(kind.word)) { theirs, mine ->
            val own = mine.associateBy { it.id }
            val server = theirs.associate { it.id to read<T>(kind, "server", it.id, it.body) }
            mine.filter { !it.removed && it.id !in server }.map { seen<T>(kind, it, null) } +
                theirs.mapNotNull { row ->
                    val value = server.getValue(row.id)
                    when (val waiting = own[row.id]) {
                        null -> Seen(value, waiting = false, server = value, change = row.change)
                        else -> if (waiting.removed) null else seen(kind, waiting, value)
                    }
                }
        }.distinctUntilChanged().flowOn(Dispatchers.Default)

    fun <T : Kept> one(kind: Kind, id: String): Flow<Seen<T>?> =
        combine(records.watchOne(kind.word, id), records.watchMineOne(kind.word, id)) { row, mine ->
            val server = row?.let { read<T>(kind, "server", id, it.body) }
            when {
                mine == null -> server?.let { Seen(it, waiting = false, server = it) }
                mine.removed -> null
                else -> seen(kind, mine, server)
            }
        }.distinctUntilChanged().flowOn(Dispatchers.Default)

    private fun <T : Kept> seen(kind: Kind, mine: MineRow, server: T?) =
        Seen(read<T>(kind, "mine", mine.id, mine.body), waiting = true, server = server)

    fun profile(): Flow<Seen<Profile>?> = list<Profile>(Kind.PROFILE).map { it.firstOrNull() }

    fun waiting(): Flow<List<Entry>> = outbox.watch().distinctUntilChanged()

    fun unsavedNotes(): Flow<List<UnsavedNote>> = notes.watch().distinctUntilChanged()

    fun unsavedNote(id: String): Flow<UnsavedNote?> = notes.watchOne(id).distinctUntilChanged()

    suspend fun waitingNow(): List<Entry> = outbox.all()

    suspend fun unsentCount(): Int =
        outbox.all().size + notes.all().size + if (lostDetails().first() == null) 0 else 1

    /** Null when the server has them again. */
    fun lostDetails(): Flow<Details?> = combine(watchAs<Details>(Values.LOST_DETAILS), profile()) { lost, seen ->
        lost.takeIf { it != seen?.server?.details }
    }.distinctUntilChanged()

    /** Later changes of these details have nothing to do with the restore any more. */
    internal suspend fun forgetFoundDetails() {
        if (value(Values.LOST_DETAILS) != null && lostDetails().first() == null) forget(Values.LOST_DETAILS)
    }

    /** The record as the owner sees it now. */
    @Suppress("UNCHECKED_CAST")
    suspend fun <T : Kept> find(kind: Kind, id: String): T? {
        val mine = records.findMine(kind.word, id)
        if (mine != null) return if (mine.removed) null else kind.read(mine.body) as T
        return server(kind, id) as T?
    }

    internal suspend fun server(kind: Kind, id: String): Kept? =
        records.find(copyInUse(), kind.word, id)?.let { kind.read(it.body) }

    internal suspend fun copyInUse(): Int = values.get(Values.COPY)?.toInt() ?: 0

    // Single values

    suspend fun value(name: String): String? = values.get(name)

    suspend fun put(name: String, value: String) = values.put(ValueRow(name, value))

    suspend fun forget(name: String) = values.remove(name)

    fun watch(name: String): Flow<String?> = values.watch(name).distinctUntilChanged()

    inline fun <reified T> watchAs(name: String): Flow<T?> =
        watch(name).map { it?.let { text -> wire.decodeFromString<T>(text) } }

    suspend inline fun <reified T> valueAs(name: String): T? = value(name)?.let { wire.decodeFromString<T>(it) }

    // Changes by the owner

    private suspend fun change(work: suspend () -> Unit) {
        withContext(Dispatchers.IO) { db.withTransaction(work) }
        added()
    }

    /** Creates or changes a customer, price, tax rate, draft or the business details. */
    /** `opened` is what the form showed at first; null for a new record. */
    suspend fun save(record: Kept, opened: Kept? = null) = change {
        if (opened == null) put(record) else putOn(opened, record)
    }

    /**
     * Which version a change was made on. A version number alone does not tell: after a restore the server counts from
     * an older one, and the same number can come again with other content. So the content decides. When it is not what
     * the owner had on the screen, the answer is 0, which no record of the server has: it refuses the change and both
     * versions are shown.
     */
    suspend fun baseFor(opened: Kept): Int {
        val kind = Kind.of(opened)
        val there = server(kind, opened.id)
        val here = find<Kept>(kind, opened.id)
        return when {
            there == null || here == null -> opened.version // new, or removed: the server says so
            there.says(opened) -> there.version
            here.says(opened) -> opened.version // still only on this phone; what waits knows its version
            else -> NO_VERSION
        }
    }

    private fun Kept.says(other: Kept) = when (this) {
        is Document -> other is Document && state == other.state && sameDraft(this, other)
        else -> forSaving(null) == other.forSaving(null)
    }

    private suspend fun putOn(opened: Kept, record: Kept) {
        val base = baseFor(opened)
        put(record, base, strange = base == NO_VERSION && opened.version != base)
    }

    /**
     * Changes the draft that was on the screen. What another device changed meanwhile stays when it is something else;
     * when it is the same thing, both versions go to the owner.
     */
    suspend fun changeDraft(opened: Document, how: (Document) -> Document) = change {
        val wanted = how(opened)
        val removedHere = records.findMine(Kind.DOCUMENT.word, opened.id)?.removed == true
        if (wanted == opened || removedHere) return@change
        val merged = mergeDraft(opened, wanted, find(Kind.DOCUMENT, opened.id))
        if (merged != null) put(merged) else putOn(opened, wanted)
    }

    /** The same for the days of the reminders. */
    suspend fun changeReminders(opened: Profile, quoteDays: Int, invoiceDays: Int) = change {
        fun days(it: Profile) = it.remindQuoteDays to it.remindInvoiceDays
        val now = find<Profile>(Kind.PROFILE, opened.id)?.takeIf { days(it) == days(opened) }
        val wanted = (now ?: opened).copy(remindQuoteDays = quoteDays, remindInvoiceDays = invoiceDays)
        if (now != null) put(wanted) else putOn(opened, wanted)
    }

    /** `base` is the version that was on the screen when the change was made. */
    internal suspend fun put(given: Kept, base: Int = given.version, strange: Boolean = false) {
        val record = if (given is Document) given.withPreview() else given
        val kind = Kind.of(record)
        val server = server(kind, record.id)
        val key = kind.key(record.id)
        records.putMine(MineRow(kind.word, record.id, record.text(), removed = false))
        val same = outbox.about(key)
        val body = record.forSaving(server)
        when (val place = Outbox.placeFor(same)) {
            is Outbox.Place.Into -> outbox.update(
                place.entry.copy(
                    body = body, needs = record.needs(),
                    base = if (strange && !place.entry.creates) base else place.entry.base,
                ).let { if (place.again) it.ready() else it },
            )
            Outbox.Place.AtTheEnd -> outbox.add(
                Entry(
                    record = key,
                    op = Op.SAVE,
                    method = "PUT",
                    path = kind.address(record.id),
                    body = body,
                    base = base,
                    gives = kind.word,
                    creates = server == null && same.none { it.creates },
                    needs = record.needs(),
                ),
            )
        }
    }

    /**
     * After a restore, for what the server lost or has in an older state. An edit that waits already is newer than
     * that and takes its place. Lines keep the price that the owner saw.
     */
    internal suspend fun sendAgain(record: Kept, base: Int) {
        val kind = Kind.of(record)
        val server = server(kind, record.id)
        val waiting = outbox.about(kind.key(record.id)).filter { it.op == Op.SAVE }
        val newest = if (waiting.isEmpty()) record else find<Kept>(kind, record.id) ?: record
        val kept = when (newest) {
            is Document -> newest.withKeptPrices(server as? Document)
            is Profile -> newest.with((server as? Profile ?: newest).details) // these need the approval
            else -> newest
        }
        if (waiting.isEmpty()) {
            if (server?.says(kept) != true) put(kept, base)
            return
        }
        records.putMine(MineRow(kind.word, record.id, kept.text(), removed = false))
        waiting.drop(1).forEach { outbox.remove(it.seq) }
        val entry = waiting.first().copy(
            body = kept.forSaving(server), needs = kept.needs(), base = base, creates = server == null,
            maybeArrived = false,
        )
        outbox.update(entry.ready()) // an earlier refusal was about what the server had before
    }

    /** The draft of a credit note is made by the server from its invoice, so its command is given again. */
    internal suspend fun creditAgain(note: Document) {
        val invoice = note.correctsId ?: return
        records.putMine(MineRow(Kind.DOCUMENT.word, note.id, note.text(), removed = false))
        outbox.add(creditCommand(note.id, invoice, note.reason))
    }

    internal suspend fun switchAiAgain(profile: Profile) = outbox.add(
        command(Kind.PROFILE.key(profile.id), Op.OTHER, "/profile/ai", wire.encodeToString(Switch(profile.aiOn)), Kind.PROFILE.word),
    )

    suspend fun remove(kind: Kind, id: String) = change {
        val key = kind.key(id)
        val removal = Outbox.removal(outbox.about(key))
        removal.drop.forEach { outbox.remove(it.seq) }
        if (kind == Kind.CAPTURE) dropFilesOf(find<Capture>(kind, id))
        if (removal.send) {
            records.putMine(MineRow(kind.word, id, find<Kept>(kind, id)?.text().orEmpty(), removed = true))
            outbox.add(command(key, Op.REMOVE, "${kind.address(id)}/remove"))
        } else {
            records.removeMine(kind.word, id)
        }
    }

    private fun command(record: String, op: String, path: String, body: String? = null, gives: String = "") =
        Entry(record = record, op = op, method = "POST", path = path, body = body, base = null, gives = gives)

    // Documents

    suspend fun mark(document: Document, mark: String) = change {
        val key = Kind.DOCUMENT.key(document.id)
        val last = outbox.about(key).lastOrNull()
        val marked = document.copy(state = afterMark(mark))
        records.putMine(MineRow(Kind.DOCUMENT.word, document.id, marked.text(), removed = false))
        if (mark == "undo" && last?.op == Op.MARK && !last.maybeArrived) {
            outbox.remove(last.seq)
            if (outbox.about(key).isEmpty()) records.removeMine(Kind.DOCUMENT.word, document.id)
        } else {
            val body = wire.encodeToString(MarkIn(newId(), mark))
            outbox.add(command(key, Op.MARK, "/documents/${document.id}/mark", body, Kind.DOCUMENT.word))
        }
    }

    /** The server copies the quote's lines at the quote's prices. Until then this phone shows its own copy. */
    suspend fun makeInvoice(quote: Document, days: Int): String {
        val id = newId()
        val invoice = quote.copy(
            id = id, version = 0, kind = Kinds.INVOICE, state = States.DRAFT, number = null, issuedOn = null,
            dueOn = null, notes = "", days = days, fromQuoteId = quote.id, pdfId = null, captureId = null,
            chasedOn = null, madeBy = "owner", fingerprint = "", expired = false,
        )
        makeFrom(invoice, madeFrom(id, quote.id, "invoice", wire.encodeToString(NewId(id))))
        return id
    }

    suspend fun makeCreditNote(invoice: Document, reason: String): String {
        val id = newId()
        val note = invoice.copy(
            id = id, version = 0, kind = Kinds.CREDIT_NOTE, state = States.DRAFT, number = null, issuedOn = null,
            dueOn = null, notes = "", days = 0, reason = reason, correctsId = invoice.id,
            correctsNumber = invoice.number, pdfId = null, chasedOn = null, madeBy = "owner", fingerprint = "",
            fromQuoteId = null,
        )
        makeFrom(note, creditCommand(id, invoice.id, reason))
        return id
    }

    private fun creditCommand(id: String, invoice: String, reason: String) =
        madeFrom(id, invoice, "credit", wire.encodeToString(CreditIn(id, reason)))

    private fun madeFrom(id: String, source: String, word: String, body: String) =
        command(Kind.DOCUMENT.key(id), Op.OTHER, "/documents/$source/$word", body, Kind.DOCUMENT.word)
            .copy(creates = true, after = setOf(Kind.DOCUMENT.key(source)))

    private suspend fun makeFrom(made: Document, command: Entry) = change {
        records.putMine(MineRow(Kind.DOCUMENT.word, made.id, made.text(), removed = false))
        outbox.add(command)
    }

    suspend fun saidWrong(document: Document) = change {
        put(Values.saidWrong(document.id), "yes")
        outbox.add(command("wrong:${document.id}", Op.OTHER, "/documents/${document.id}/wrong"))
    }

    suspend fun messageShared(message: Message) = change {
        val shared = message.copy(state = "shared")
        records.putMine(MineRow(Kind.MESSAGE.word, message.id, shared.text(), removed = false))
        val key = Kind.MESSAGE.key(message.id)
        outbox.add(command(key, Op.OTHER, "/messages/${message.id}/shared", gives = Kind.MESSAGE.word))
    }

    // Notes

    suspend fun startNote(id: String = newId()): String {
        notes.put(UnsavedNote(id, Instant.now().toString()))
        return id
    }

    suspend fun changeNote(id: String, how: (UnsavedNote) -> UnsavedNote) = db.withTransaction {
        notes.find(id)?.let { notes.put(how(it)) }
        Unit
    }

    suspend fun file(id: String): FileRow? = notes.file(id)

    /** False when the note was deleted meanwhile. Then the file goes too. */
    suspend fun addFile(file: FileRow, change: (UnsavedNote) -> UnsavedNote, note: String): Boolean {
        val added = db.withTransaction {
            notes.find(note)?.let {
                notes.putFile(file)
                notes.put(change(it))
            } != null
        }
        if (!added) files.note(file.name).delete()
        return added
    }

    suspend fun dropFile(id: String) {
        val file = notes.file(id) ?: return
        notes.removeFile(id)
        files.note(file.name).delete()
    }

    suspend fun dropNote(id: String) {
        val note = notes.find(id) ?: return
        notes.remove(id)
        (listOfNotNull(note.voiceId) + note.photoIds).forEach { dropFile(it) }
    }

    /** From an unsaved note to one in the outbox: its files first, then the note that names them. */
    suspend fun saveNote(id: String, wantsDraft: Boolean) = change {
        val note = notes.find(id) ?: return@change
        val names = listOfNotNull(note.voiceId) + note.photoIds
        names.forEach { addUpload(it) }
        val capture = Capture(
            id = note.id,
            text = note.text.trim(),
            recordedAt = note.startedAt,
            voiceId = note.voiceId,
            photoIds = note.photoIds,
            customerId = note.customerId,
        )
        addCapture(capture, wantsDraft)
        notes.remove(id)
    }

    private suspend fun addUpload(id: String) {
        val key = "file:$id"
        if (outbox.about(key).isNotEmpty()) return
        outbox.add(
            Entry(
                record = key, op = Op.FILE, method = "PUT", path = "/files/$id", body = null, base = null,
                gives = "", creates = true,
            ),
        )
    }

    private suspend fun addCapture(capture: Capture, wantsDraft: Boolean) {
        records.putMine(MineRow(Kind.CAPTURE.word, capture.id, capture.text(), removed = false))
        val names = listOfNotNull(capture.voiceId) + capture.photoIds
        outbox.add(
            Entry(
                record = Kind.CAPTURE.key(capture.id),
                op = Op.OTHER,
                method = "PUT",
                path = Kind.CAPTURE.address(capture.id),
                body = wire.encodeToString(capture.forSending(wantsDraft)),
                base = null,
                gives = Kind.CAPTURE.word,
                creates = true,
                needs = names.map { "file:$it" }.toSet() +
                    setOfNotNull(capture.customerId?.let(Kind.CUSTOMER::key)),
            ),
        )
    }

    private fun Capture.forSending(wantsDraft: Boolean) =
        CaptureIn(text, recordedAt, voiceId, photoIds, customerId, wantsDraft)

    /** "Try again" and "stop" of a draft that AI is making. */
    suspend fun captureCommand(capture: Capture, word: String) = change {
        val shown = capture.copy(state = if (word == "again") CaptureState.WORKING else CaptureState.KEPT)
        records.putMine(MineRow(Kind.CAPTURE.word, capture.id, shown.text(), removed = false))
        val key = Kind.CAPTURE.key(capture.id)
        outbox.add(command(key, Op.OTHER, "/captures/${capture.id}/$word", gives = Kind.CAPTURE.word))
    }

    private suspend fun dropFilesOf(capture: Capture?) {
        for (id in listOfNotNull(capture?.voiceId) + capture?.photoIds.orEmpty()) {
            outbox.about("file:$id").forEach { outbox.remove(it.seq) }
            dropFile(id)
        }
    }

    // What the owner decides about a parked entry

    /** Gives up this change. What the server has is shown again. */
    suspend fun discard(seq: Long) = change {
        val entry = outbox.find(seq) ?: return@change
        val (word, id) = entry.record.split(":", limit = 2).let { it[0] to it.getOrElse(1) { "" } }
        val kind = Kind.of(word)
        when {
            word == "file" -> leaveOutFile(entry, id)
            entry.op == Op.OTHER && kind == Kind.CAPTURE && entry.creates -> {
                outbox.about(entry.record).forEach { outbox.remove(it.seq) }
                dropFilesOf(find<Capture>(kind, id))
                records.removeMine(word, id)
            }
            kind != null -> {
                outbox.about(entry.record).filter { it.seq >= seq }.forEach { outbox.remove(it.seq) }
                takeCopyOf(entry)
                if (outbox.about(entry.record).isEmpty()) records.removeMine(word, id)
            }
            else -> outbox.remove(seq)
        }
    }

    /** The note goes without this file. A note that has nothing else goes with it. */
    private suspend fun leaveOutFile(entry: Entry, id: String) {
        outbox.remove(entry.seq)
        dropFile(id)
        val owner = outbox.all().firstOrNull { entry.record in it.needs } ?: return
        val body = wire.decodeFromString<CaptureIn>(owner.body ?: return)
        val left = body.copy(voiceId = body.voiceId.takeIf { it != id }, photoIds = body.photoIds - id)
        val noteId = owner.record.substringAfter(":")
        if (left.text.isBlank() && left.voiceId == null && left.photoIds.isEmpty()) {
            outbox.remove(owner.seq)
            records.removeMine(Kind.CAPTURE.word, noteId)
            return
        }
        outbox.update(owner.copy(body = wire.encodeToString(left), needs = owner.needs - entry.record))
        find<Capture>(Kind.CAPTURE, noteId)?.let {
            val seen = it.copy(voiceId = left.voiceId, photoIds = left.photoIds)
            records.putMine(MineRow(Kind.CAPTURE.word, noteId, seen.text(), removed = false))
        }
    }

    private suspend fun takeCopyOf(entry: Entry): Kept? {
        val theirs = entry.theirs?.let { wire.decodeFromString<Change>(it) } ?: return null
        return theirs.record()?.also { putServer(copyInUse(), it, Held.ANSWERED) }
    }

    /** The owner's version wins, or lives on as a new record when the old one is closed. */
    suspend fun keepMine(seq: Long) = change {
        val entry = outbox.find(seq) ?: return@change
        val kind = Kind.of(entry.record.substringBefore(":")) ?: return@change
        val id = entry.record.substringAfter(":")
        val shown = find<Kept>(kind, id) ?: return@change
        val theirs = takeCopyOf(entry)
        val gone = entry.code != "changed_elsewhere" // then all of its lines are new to the server
        val mine = if (shown is Document) shown.withKeptPrices(if (gone) null else theirs as? Document) else shown
        if (!gone) {
            records.putMine(MineRow(kind.word, id, mine.text(), removed = false))
            val body = mine.forSaving(theirs)
            outbox.update(
                entry.copy(body = body, needs = mine.needs(), base = theirs?.version ?: entry.base).ready(),
            )
            return@change
        }
        outbox.about(entry.record).forEach { outbox.remove(it.seq) }
        records.removeMine(kind.word, id)
        if (entry.code == "removed_elsewhere") records.remove(copyInUse(), kind.word, id)
        val fresh = asNew(mine)
        put(fresh)
        useInstead(id, fresh.id)
    }

    private fun asNew(record: Kept): Kept = when (record) {
        is Document -> record.copy(
            id = newId(), version = 0, state = States.DRAFT, captureId = null, heard = null, suggestion = null,
            lines = record.lines.map { it.copy(id = newId()) },
        )
        is Customer -> record.copy(id = newId(), version = 0)
        is Price -> record.copy(id = newId(), version = 0)
        is TaxRate -> record.copy(id = newId(), version = 0)
        else -> error("only the owner's own records can become new ones")
    }

    /** Waiting work that names the old record names the new one from now on. Ids are unique in every text. */
    private suspend fun useInstead(old: String, new: String) {
        for (entry in outbox.all()) {
            if (entry.body?.contains(old) != true && entry.needs.none { old in it }) continue
            val needs = entry.needs.map { it.replace(old, new) }.toSet()
            outbox.update(entry.copy(body = entry.body?.replace(old, new), needs = needs))
        }
        for (row in records.allMine()) {
            if (old in row.body) records.putMine(row.copy(body = row.body.replace(old, new)))
        }
    }

    /** A lost document is back on the server, so what was refused because it was missing has a chance again. */
    suspend fun isBack(document: String) = change {
        outbox.all().filter { it.parked && it.code == "not_found" && it.path.startsWith("/documents/$document/") }
            .forEach { outbox.update(it.ready()) }
    }

    suspend fun tryAgain(seq: Long) = change {
        outbox.find(seq)?.let { outbox.update(it.ready()) }
    }

    /** A direct save took the place of whatever still waited about this record. */
    suspend fun settled(kind: Kind, id: String) = db.withTransaction {
        outbox.about(kind.key(id)).forEach { outbox.remove(it.seq) }
        records.removeMine(kind.word, id)
    }

    internal fun Entry.ready() =
        copy(parked = false, code = "", words = "", theirs = null, notBefore = 0, tries = 0)

    // Used by Sync

    internal suspend fun putServer(copy: Int, record: Kept, change: Long) {
        val kind = Kind.of(record)
        val before = records.find(copy, kind.word, record.id)
        // Two answers can cross on the way. The older one never wins.
        if (before != null && before.version > record.version) return
        records.put(RecordRow(copy, kind.word, record.id, record.version, change, record.text()))
    }

    /** An answer of the server to something that did not go through the outbox, such as issuing. */
    suspend fun take(record: Kept) = db.withTransaction { putServer(copyInUse(), record, Held.ANSWERED) }

    internal suspend fun uploadAgain(id: String) {
        val file = notes.file(id) ?: return
        notes.putFile(file.copy(sent = false))
        addUpload(id)
    }

    internal suspend fun sendCaptureAgain(capture: Capture) {
        val names = listOfNotNull(capture.voiceId) + capture.photoIds
        val here = names.filter { notes.file(it) != null }
        here.forEach { uploadAgain(it) }
        // Without its voice file the note keeps at least the words that were heard.
        val words = if (capture.voiceId in here) "" else capture.heard
        val again = capture.copy(
            version = 0,
            state = CaptureState.HERE,
            text = listOf(capture.text, words).filter(String::isNotBlank).joinToString("\n"),
            voiceId = capture.voiceId?.takeIf(here::contains),
            photoIds = capture.photoIds.filter(here::contains),
        )
        if (again.text.isNotBlank() || here.isNotEmpty()) addCapture(again, wantsDraft = capture.documentId == null)
    }

    /**
     * Everything of this business leaves the phone. The owner's name goes first: when the phone stops in between, what
     * is left belongs to nobody and is removed before the next sign-in.
     */
    suspend fun wipe() = withContext(Dispatchers.IO) {
        forget(Values.BUSINESS)
        files.clear()
        db.clearAllTables()
        decoded.clear()
    }

    companion object {
        /** No record of the server has it. */
        private const val NO_VERSION = 0

        fun newId(): String = UUID.randomUUID().toString()
    }
}
