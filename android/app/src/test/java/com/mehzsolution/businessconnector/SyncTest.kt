package com.mehzsolution.businessconnector

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import com.mehzsolution.businessconnector.data.Account
import com.mehzsolution.businessconnector.data.Answer
import com.mehzsolution.businessconnector.data.AppDatabase
import com.mehzsolution.businessconnector.data.Courier
import com.mehzsolution.businessconnector.data.FileRow
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Online
import com.mehzsolution.businessconnector.data.RecordRow
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.data.Sync
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.data.forSaving
import com.mehzsolution.businessconnector.data.text
import com.mehzsolution.businessconnector.media.Files
import com.mehzsolution.businessconnector.net.Vault
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.CreditIn
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.rules.Device
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.DocumentIn
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.Line
import com.mehzsolution.businessconnector.rules.LostMark
import com.mehzsolution.businessconnector.rules.Me
import com.mehzsolution.businessconnector.rules.Outbox
import com.mehzsolution.businessconnector.rules.Price
import com.mehzsolution.businessconnector.rules.PriceFrom
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.rules.TaxRate
import com.mehzsolution.businessconnector.rules.details
import com.mehzsolution.businessconnector.rules.hex
import com.mehzsolution.businessconnector.rules.lineFrom
import com.mehzsolution.businessconnector.rules.sha256
import com.mehzsolution.businessconnector.rules.wire
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

/** The store and the sync against a real database and a small server with the same rules as the real one. */
@RunWith(RobolectricTestRunner::class)
class SyncTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val web = MockWebServer()
    private val server = SmallServer()
    private val file = MemoryFile(signedIn())
    private var clock = 1_000_000L
    private lateinit var db: AppDatabase
    private lateinit var store: Store
    private lateinit var sync: Sync
    private val anna = Customer("anna", 0, "Anna Cole")

    @Before
    fun start() {
        web.dispatcher = server
        web.start()
        open()
    }

    private fun open() {
        db = AppDatabase.open(context)
        store = Store(db, Files(context))
        val vault = Vault(file)
        sync = Sync(store, api(web, vault), vault, { clock })
    }

    @After
    fun stop() {
        db.close()
        web.close()
    }

    private suspend fun <T : Kept> seen(kind: Kind, id: String) = store.one<T>(kind, id).first()

    private suspend fun entries() = store.waitingNow()

    private fun later() {
        clock += TimeUnit.HOURS.toMillis(1)
    }

    @Test
    fun `work without a signal waits, survives a stop of the app and then arrives once`() = runBlocking {
        sync.run()
        store.save(anna)
        val draft = Document("quote", customerId = "anna", about = "Tap", lines = listOf(Line("l", "Work", price = 5, priceFrom = PriceFrom.TYPED)))
        store.save(draft)
        assertTrue(checkNotNull(seen<Customer>(Kind.CUSTOMER, "anna")).waiting)
        db.close() // the app is killed
        open()
        assertEquals(listOf("customer:anna", "document:quote"), entries().map { it.record })
        sync.run()
        assertEquals("Anna Cole", server.find<Customer>("anna")?.name)
        assertEquals("Tap", server.find<Document>("quote")?.about)
        assertEquals(emptyList<Any>(), entries())
        assertFalse(checkNotNull(seen<Customer>(Kind.CUSTOMER, "anna")).waiting)
        assertEquals(1, server.calls.count { it == "PUT /customers/anna" })
    }

    @Test
    fun `edits of a waiting record become one, and a lost answer is no conflict`() = runBlocking {
        sync.run()
        store.save(anna.copy(name = "A"))
        store.save(anna.copy(name = "An"))
        assertEquals(1, entries().size)
        server.losesAnswer += "PUT /customers/anna"
        sync.run()
        server.losesAnswer.clear()
        assertTrue(sync.status.value.noSignal)
        assertEquals("the server has it, and this phone cannot know", "An", server.find<Customer>("anna")?.name)
        store.save(checkNotNull(seen<Customer>(Kind.CUSTOMER, "anna")).value.copy(name = "Anna"))
        assertEquals("the sent words stay as they were", 2, entries().size)
        later()
        sync.run()
        assertEquals("Anna", server.find<Customer>("anna")?.name)
        assertEquals(emptyList<Any>(), entries())
        assertFalse(sync.status.value.noSignal)
    }

    @Test
    fun `an entry that needs the owner is parked and the others go on`() = runBlocking {
        server.instead["PUT /customers/anna"] = ArrayDeque(listOf(problem(422, "check_fields")))
        store.save(anna)
        store.save(Document("quote", customerId = "anna"))
        store.save(Price("tap", name = "Tap", price = 1))
        sync.run()
        assertEquals("Tap", server.find<Price>("tap")?.name)
        val (parked, held) = entries()
        assertTrue(parked.parked)
        assertEquals("check_fields" to "The server's words", parked.code to parked.words)
        assertFalse("the draft waits for its customer", held.parked)
        store.save(anna.copy(name = "Anna"))
        sync.run()
        assertEquals("Anna", server.find<Customer>("anna")?.name)
        assertEquals("anna", server.find<Document>("quote")?.customerId)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `a busy server gets growing pauses`() = runBlocking {
        server.instead["PUT /customers/anna"] = ArrayDeque(List(2) { problem(500, "our_side") })
        store.save(anna)
        store.save(Price("tap", name = "Tap", price = 1))
        assertFalse("something is left for later", sync.run())
        assertEquals("another record does not wait", "Tap", server.find<Price>("tap")?.name)
        assertEquals(clock + 5_000, entries().single().notBefore)
        sync.run()
        assertEquals("not before its time", 1, server.calls.count { it == "PUT /customers/anna" })
        clock += 5_000
        sync.run()
        assertEquals(clock + 10_000, entries().single().notBefore)
        sync.endPauses()
        assertTrue(sync.run())
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `two versions wait for the owner, who keeps one of them`() = runBlocking {
        for (keep in listOf(true, false)) {
            val id = "customer-$keep"
            server.put(Customer(id, 1, "Old"))
            sync.run()
            server.put(Customer(id, 2, "Theirs"))
            store.save(Customer(id, 1, "Mine"))
            sync.run()
            val parked = entries().single()
            assertEquals("changed_elsewhere", parked.code)
            val both = checkNotNull(seen<Customer>(Kind.CUSTOMER, id))
            assertEquals("Mine" to "Theirs", both.value.name to both.server?.name)
            if (keep) store.keepMine(parked.seq) else store.discard(parked.seq)
            sync.run()
            assertEquals(if (keep) "Mine" else "Theirs", server.find<Customer>(id)?.name)
            assertEquals(if (keep) "Mine" else "Theirs", seen<Customer>(Kind.CUSTOMER, id)?.value?.name)
            assertEquals(emptyList<Any>(), entries())
        }
    }

    @Test
    fun `a record that was removed elsewhere can live on as a new one, also in what names it`() = runBlocking {
        server.put(anna.copy(version = 1))
        sync.run()
        server.put(anna.copy(version = 2), removed = true)
        store.save(anna.copy(version = 1, name = "Anna"))
        store.save(Document("quote", customerId = "anna"))
        server.instead["PUT /documents/quote"] = ArrayDeque(listOf(problem(422, "unknown_customer")))
        sync.run()
        store.keepMine(entries().first { it.record == "customer:anna" }.seq)
        val fresh = server.rows.size
        store.tryAgain(entries().first { it.record == "document:quote" }.seq)
        sync.run()
        val new = store.list<Customer>(Kind.CUSTOMER).first().single().value
        assertEquals("Anna", new.name)
        assertEquals(new.id, server.find<Document>("quote")?.customerId)
        assertTrue(server.rows.size > fresh)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `the copy comes in pages and removals arrive`() = runBlocking {
        server.pageSize = 3
        repeat(8) { server.put(Customer("c$it", 1, "Customer $it")) }
        sync.run()
        assertEquals(8, store.list<Customer>(Kind.CUSTOMER).first().size)
        server.put(Customer("c3", 2, "Customer 3"), removed = true)
        server.put(Customer("c4", 2, "Four"))
        sync.run()
        assertEquals(7, store.list<Customer>(Kind.CUSTOMER).first().size)
        assertEquals("Four", seen<Customer>(Kind.CUSTOMER, "c4")?.value?.name)
        assertEquals(server.counter.toString(), store.value(Values.CURSOR))
    }

    @Test
    fun `a first load that took too long begins again from the start`() = runBlocking {
        server.pageSize = 2
        repeat(6) { server.put(Customer("c$it", 1, "Customer $it")) }
        server.beginAgain = 1
        sync.run()
        assertEquals(6, store.list<Customer>(Kind.CUSTOMER).first().size)
        assertEquals("1", store.value(Values.GENERATION))
        assertFalse(sync.status.value.noSignal)
    }

    @Test
    fun `a file that came too slowly is sent again later`() = runBlocking {
        val note = store.startNote("note")
        val content = byteArrayOf(1, 2, 3)
        store.files.note("photo.jpg").writeBytes(content)
        store.addFile(FileRow("photo", "photo", "photo.jpg", hex(sha256(content)), 3), { it.copy(photoIds = listOf("photo")) }, note)
        store.saveNote(note, wantsDraft = false)
        server.instead["PUT /files/photo"] =
            ArrayDeque(listOf(problem(503, "too_slow"), problem(429, "too_many_requests")))
        repeat(3) {
            sync.run()
            assertTrue(entries().none { it.parked })
            later()
        }
        assertEquals(listOf("photo"), server.find<Capture>("note")?.photoIds)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `a page that breaks off is asked for again and nothing is half there`() = runBlocking {
        server.put(anna.copy(version = 1))
        server.instead["GET /changes"] = ArrayDeque(List(9) { lost() })
        sync.run()
        assertNull(seen<Customer>(Kind.CUSTOMER, "anna"))
        server.instead.clear()
        sync.run()
        assertEquals("Anna Cole", seen<Customer>(Kind.CUSTOMER, "anna")?.value?.name)
    }

    @Test
    fun `a waiting edit is never overwritten by what arrives`() = runBlocking {
        server.put(anna.copy(version = 1))
        sync.run()
        store.save(anna.copy(version = 1, name = "Mine"))
        server.instead["PUT /customers/anna"] = ArrayDeque(listOf(problem(500, "our_side")))
        server.put(anna.copy(version = 2, name = "Theirs"))
        sync.run()
        val both = checkNotNull(seen<Customer>(Kind.CUSTOMER, "anna"))
        assertEquals("Mine" to "Theirs", both.value.name to both.server?.name)
    }

    @Test
    fun `files go before their note and stay here until the note is answered`() = runBlocking {
        val note = store.startNote("note")
        val content = byteArrayOf(1, 2, 3)
        store.files.note("photo.jpg").writeBytes(content)
        store.addFile(FileRow("photo", "photo", "photo.jpg", hex(sha256(content)), 3), { it.copy(photoIds = listOf("photo")) }, note)
        store.changeNote(note) { it.copy(text = "New tap") }
        store.saveNote(note, wantsDraft = false)
        server.instead["PUT /files/photo"] = ArrayDeque(listOf(problem(503, "uploads_paused")))
        sync.run()
        assertTrue(sync.status.value.uploadsPaused)
        assertNull("the note waits for its photo", server.find<Capture>("note"))
        assertTrue(store.files.note("photo.jpg").exists())
        later()
        sync.run()
        val sent = server.calls.filter { it.startsWith("PUT") }
        assertEquals(listOf("PUT /files/photo", "PUT /files/photo", "PUT /captures/note"), sent)
        assertEquals("New tap", server.find<Capture>("note")?.text)
        assertFalse("answered, so the phone does not need it", store.files.note("photo.jpg").exists())
        assertEquals(0, store.unsentCount())
    }

    @Test
    fun `a file that is gone is parked, and the note can go without it`() = runBlocking {
        val note = store.startNote("note")
        store.addFile(FileRow("photo", "photo", "photo.jpg", "00", 3), { it.copy(photoIds = listOf("photo"), text = "Tap") }, note)
        store.saveNote(note, wantsDraft = false)
        sync.run()
        val parked = entries().first { it.parked }
        assertEquals("file_missing", parked.code)
        store.discard(parked.seq)
        sync.run()
        assertEquals(emptyList<String>(), server.find<Capture>("note")?.photoIds)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `marks go in order, a quick undo is not sent, and an invoice waits for them`() = runBlocking {
        val quote = Document("quote", 1, state = States.ISSUED, number = "Q-0001", lines = listOf(Line("l", price = 7)))
        server.put(quote)
        sync.run()
        store.mark(quote, "accepted")
        assertEquals(States.ACCEPTED, seen<Document>(Kind.DOCUMENT, "quote")?.value?.state)
        store.mark(quote, "undo")
        assertEquals(emptyList<Any>(), entries())
        store.mark(quote, "accepted")
        val made = store.makeInvoice(quote, 14)
        assertEquals(Kinds.INVOICE, seen<Document>(Kind.DOCUMENT, made)?.value?.kind)
        server.instead["POST /documents/quote/invoice"] =
            ArrayDeque(listOf(json(200, """{"id":"$made","version":1,"kind":"invoice","state":"draft"}""")))
        sync.run()
        assertEquals(listOf("POST /documents/quote/mark", "POST /documents/quote/invoice"), server.calls.filter { it.startsWith("POST") })
        assertEquals(States.ACCEPTED, server.find<Document>("quote")?.state)
        assertFalse(checkNotNull(seen<Document>(Kind.DOCUMENT, made)).waiting)
    }

    @Test
    fun `what never left the phone is removed without a word`() = runBlocking {
        store.save(anna)
        store.remove(Kind.CUSTOMER, "anna")
        assertEquals(emptyList<Any>(), entries())
        assertNull(seen<Customer>(Kind.CUSTOMER, "anna"))
        server.put(anna.copy(version = 1))
        sync.run()
        store.remove(Kind.CUSTOMER, "anna")
        assertNull(seen<Customer>(Kind.CUSTOMER, "anna"))
        sync.run()
        assertNull(server.find<Customer>("anna"))
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `after a restore the server gets back only what it lost`() = runBlocking {
        val rate = TaxRate("rate", 1, "VAT", "20")
        val tap = Price("tap", 1, "Tap", price = 10, taxRateId = "rate")
        server.put(rate)
        server.put(Customer("removed", 1, "Removed on purpose"))
        server.put(Document("marked", 1, state = States.ISSUED, number = "Q-0001"))
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(anna.copy(version = 1))
        server.put(tap)
        server.put(Document("draft", 1, customerId = "anna", lines = listOf(lineFrom(tap, rate, "l"))))
        server.put(Document("issued", 2, state = States.ISSUED, number = "Q-0002", total = 5))
        server.put(Document("marked", 2, state = States.ACCEPTED, number = "Q-0001"))
        sync.run()

        server.rows.clear()
        server.rows += backup - "removed"
        server.generation = 2
        server.counter = backupCounter + 1
        server.restoredCounter = backupCounter
        server.calls.clear()
        store.save(Customer("new", 0, "Made meanwhile"))
        sync.run()

        assertEquals("Anna Cole", server.find<Customer>("anna")?.name)
        assertEquals(10L, server.find<Price>("tap")?.price)
        assertEquals("anna", server.find<Document>("draft")?.customerId)
        assertEquals("Made meanwhile", server.find<Customer>("new")?.name)
        assertNull("removed on purpose stays removed", server.find<Customer>("removed"))
        assertNull(seen<Customer>(Kind.CUSTOMER, "removed"))
        val claims = server.calls.filter { it.startsWith("POST /restore") }
        assertEquals(listOf("POST /restore/documents", "POST /restore/marks"), claims)
        assertEquals("2", store.value(Values.GENERATION))
        assertEquals(emptyList<Any>(), entries())
        assertEquals("only one copy is left", 1, db.records().all(0).size.coerceAtMost(1) + db.records().all(1).size.coerceAtMost(1))
    }

    @Test
    fun `an edit that waits while the server is restored is sent as new`() = runBlocking {
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(anna.copy(version = 1))
        sync.run()
        store.save(anna.copy(version = 1, name = "Newest"))
        server.rows.clear()
        server.rows += backup
        server.generation = 2
        server.counter = backupCounter
        server.restoredCounter = backupCounter
        server.instead["PUT /customers/anna"] = ArrayDeque(listOf(problem(500, "our_side")))
        sync.run()
        later()
        sync.run()
        assertEquals("Newest", server.find<Customer>("anna")?.name)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `the old copy stays in use until the new one is whole`() = runBlocking {
        server.put(anna.copy(version = 1))
        sync.run()
        server.generation = 2
        server.pageSize = 1
        server.instead["GET /changes"] = ArrayDeque(listOf(null, null) + List(9) { lost() })
        sync.run()
        assertEquals("Anna Cole", seen<Customer>(Kind.CUSTOMER, "anna")?.value?.name)
        assertEquals("1", store.value(Values.GENERATION))
        server.instead.clear()
        sync.run()
        assertEquals("2", store.value(Values.GENERATION))
        assertEquals("Anna Cole", seen<Customer>(Kind.CUSTOMER, "anna")?.value?.name)
    }

    @Test
    fun `an old app and an ended sign-in stop everything and lose nothing`() = runBlocking {
        store.save(anna)
        server.instead["PUT /customers/anna"] = ArrayDeque<MockResponse?>(listOf(problem(426, "update_needed")))
        assertTrue(sync.run())
        assertTrue(sync.status.value.updateNeeded)
        assertEquals(1, entries().size)
        assertFalse("it was not taken", entries().single().maybeArrived)
        file.content = file.content.copy(session = null)
        db.close()
        open()
        sync.run()
        assertEquals("Anna Cole", seen<Customer>(Kind.CUSTOMER, "anna")?.value?.name)
        file.content = signedIn()
        db.close()
        open()
        sync.run()
        assertEquals("Anna Cole", server.find<Customer>("anna")?.name)
    }

    @Test
    fun `nothing is sent before the business behind a sign-in was compared`() = runBlocking {
        file.content = signedIn(checked = false)
        db.close()
        open()
        store.save(anna)
        sync.run()
        assertEquals(emptyList<String>(), server.calls)
    }

    @Test
    fun `a sign-in whose first question failed goes on with the next sync`() = runBlocking {
        file.content = signedIn(checked = false)
        val vault = Vault(file)
        val api = api(web, vault)
        val account = Account(store, vault, api) {}
        val sync = Sync(store, api, vault, { clock }, account)
        account.beforeSignIn()
        val answer = json(200, Profile("business", 1).text())
        server.instead["GET /profile"] = ArrayDeque(listOf(problem(503, "busy"), answer))
        store.save(anna)
        assertFalse("there is something to try again", sync.run())
        assertTrue(sync.status.value.noSignal)
        sync.run()
        assertEquals("Anna Cole", server.find<Customer>("anna")?.name)
        assertFalse(sync.status.value.noSignal)
    }

    @Test
    fun `an edit in the moment of sending waits behind it and arrives too`() = runBlocking {
        store.save(anna.copy(name = "An"))
        server.meanwhile["PUT /customers/anna"] = {
            runBlocking { store.save(anna.copy(name = "Anna", phone = "1")) }
        }
        sync.run()
        assertEquals(anna.copy(version = 2, name = "Anna", phone = "1"), server.find<Customer>("anna"))
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `an edit behind a refused one repairs it`() = runBlocking {
        val draft = Document("quote", about = "Tap", lines = listOf(Line("l", "Gone", price = 5, priceFrom = PriceFrom.TYPED)))
        store.save(draft)
        server.instead["PUT /documents/quote"] = ArrayDeque(listOf(problem(422, "unknown_item")))
        server.meanwhile["PUT /documents/quote"] = {
            runBlocking { store.changeDraft(checkNotNull(store.find<Document>(Kind.DOCUMENT, "quote"))) { it.copy(lines = emptyList()) } }
        }
        sync.run()
        assertEquals(emptyList<Line>(), server.find<Document>("quote")?.lines)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `a late phone does not overwrite what was changed after a restore`() = runBlocking {
        val backupCounter = server.counter
        server.put(anna.copy(version = 2, name = "From this phone"))
        sync.run()
        server.rows.remove("anna")
        server.generation = 2
        server.counter = backupCounter + 1
        server.restoredCounter = backupCounter
        server.put(anna.copy(version = 2, name = "Changed on the PC"))
        sync.run()
        assertEquals("Changed on the PC", server.find<Customer>("anna")?.name)
        val waiting = entries().single()
        assertEquals("changed_elsewhere", waiting.code)
        store.keepMine(waiting.seq)
        sync.run()
        assertEquals("From this phone", server.find<Customer>("anna")?.name)
    }

    @Test
    fun `a mark that was refused while its document was missing goes on when it is back`() = runBlocking {
        val quote = Document("quote", 1, state = States.ISSUED, number = "Q-0001")
        server.put(quote)
        sync.run()
        store.mark(quote, States.ACCEPTED)
        server.instead["POST /documents/quote/mark"] = ArrayDeque(listOf(problem(404, "not_found")))
        sync.run()
        assertTrue(entries().single().parked)
        store.isBack("quote")
        sync.run()
        assertEquals(States.ACCEPTED, server.find<Document>("quote")?.state)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `business details are saved on the newest version only while its content was seen`() = runBlocking {
        server.put(Profile("business", 1, address = "2 Mill Lane"))
        sync.run()
        val opened = checkNotNull(store.profile().first()).value.copy(remindQuoteDays = 3)
        server.put(opened.copy(version = 2)) // the smaller change of this phone was saved meanwhile
        sync.run()
        assertEquals(2, store.baseFor(opened))
        server.put(opened.copy(version = 3, address = "Another device's"))
        sync.run()
        assertEquals("the server never has this one, so it says no", 0, store.baseFor(opened))
    }

    @Test
    fun `a photo that is ready after its note was deleted leaves nothing behind`() = runBlocking {
        val photo = store.files.note("late.jpg").apply { writeBytes(byteArrayOf(1)) }
        assertFalse(store.addFile(FileRow("late", "photo", "late.jpg", "", 1), { it }, "deleted"))
        assertFalse(photo.exists())
        assertNull(store.file("late"))
    }

    private suspend fun account(checked: Boolean = true): Pair<Account, Sync> {
        file.content = signedIn(checked = checked)
        val vault = Vault(file)
        val api = api(web, vault)
        server.instead["GET /profile"] = ArrayDeque(List(5) { json(200, Profile("business", 1).text()) })
        server.instead["POST /devices/device-1/remove"] = ArrayDeque(List(2) { json(200, """{"done":true}""") })
        val account = Account(store, vault, api) {}
        return account to Sync(store, api, vault, { clock }, account)
    }

    private val line = Line("l", "Tap", quantity = "2", price = 5, priceFrom = PriceFrom.TYPED)

    @Test
    fun `a sheet that was open while another device changed the same line leads to two versions`() = runBlocking {
        server.put(Document("quote", 1, lines = listOf(line)))
        sync.run()
        val opened = checkNotNull(store.find<Document>(Kind.DOCUMENT, "quote"))
        server.put(Document("quote", 2, lines = listOf(line.copy(quantity = "9"))))
        sync.run()
        store.changeDraft(opened) { draft -> draft.copy(lines = draft.lines.map { it.copy(quantity = "3") }) }
        sync.run()
        assertEquals("9", server.find<Document>("quote")?.lines?.single()?.quantity)
        assertEquals("changed_elsewhere", entries().single().code)
        assertEquals("3", store.find<Document>(Kind.DOCUMENT, "quote")?.lines?.single()?.quantity)
    }

    @Test
    fun `a sheet that was open while another device changed something else keeps both`() = runBlocking {
        server.put(Document("quote", 1, about = "Tap", lines = listOf(line)))
        sync.run()
        val opened = checkNotNull(store.find<Document>(Kind.DOCUMENT, "quote"))
        server.put(Document("quote", 2, about = "Changed on the PC", lines = listOf(line)))
        sync.run()
        store.changeDraft(opened) { it.copy(notes = "Mine") }
        sync.run()
        val saved = server.find<Document>("quote")
        assertEquals("Changed on the PC" to "Mine", saved?.about to saved?.notes)
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `days of the reminders that were changed elsewhere are not overwritten`() = runBlocking {
        server.put(Profile("business", 1, remindQuoteDays = 7))
        sync.run()
        val opened = checkNotNull(store.profile().first()).value
        server.put(Profile("business", 2, remindQuoteDays = 9))
        sync.run()
        store.changeReminders(opened, 3, 1)
        sync.run()
        assertEquals("changed_elsewhere", entries().single().code)
        assertEquals(9, server.find<Profile>("business")?.remindQuoteDays)
        val now = checkNotNull(store.profile().first()?.server)
        store.discard(entries().single().seq)
        store.changeReminders(now, 3, 1)
        assertEquals(2, entries().single().base)
    }

    @Test
    fun `removing the copy waits for the sync that runs`() = runBlocking {
        val (account, _) = account()
        store.put(Values.BUSINESS, "business")
        store.save(anna)
        account.running.lock()
        val leaving = launch(Dispatchers.IO) { account.signOut(removeCopy = true) }
        delay(700)
        assertEquals("nothing is removed under a running sync", 1, entries().size)
        account.running.unlock()
        leaving.join()
        assertEquals(0, store.unsentCount())
        assertNull(store.value(Values.BUSINESS))
        assertNull(account.notTold.value)
    }

    @Test
    fun `a sync that is stopped by the sign-out writes nothing afterwards`() = runBlocking {
        val (account, sync) = account()
        store.put(Values.BUSINESS, "business")
        server.put(anna.copy(version = 1))
        val asked = CountDownLatch(1)
        val answers = CountDownLatch(1)
        server.meanwhile["GET /changes"] = {
            asked.countDown()
            answers.await(5, TimeUnit.SECONDS)
        }
        val running = launch(Dispatchers.IO) { sync.run() }
        assertTrue(asked.await(5, TimeUnit.SECONDS))
        val leaving = launch(Dispatchers.IO) { account.signOut(removeCopy = true) }
        delay(500)
        answers.countDown()
        joinAll(running, leaving)
        assertEquals(emptyList<Any>(), db.records().all(0) + db.records().all(1))
        assertNull(store.value(Values.BUSINESS))
        assertNull(store.value(Values.GENERATION))
    }

    @Test
    fun `a copy without an owner is not used for the next account`() = runBlocking {
        store.db.records().put(RecordRow(0, "customer", "old", 1, 1, Customer("old", 1, "Somebody else's").text()))
        store.put(Values.GENERATION, "1") // the removal of the copy was cut short
        store.put(Values.CURSOR, server.counter.toString())
        val (account, sync) = account(checked = false)
        account.beforeSignIn()
        store.save(anna) // written after the sign-in, before the first answer
        sync.run()
        assertNull(seen<Customer>(Kind.CUSTOMER, "old"))
        assertEquals("Anna Cole", server.find<Customer>("anna")?.name)
        assertEquals("business", store.value(Values.BUSINESS))
    }

    @Test
    fun `unsent work without an owner goes only after a question`() = runBlocking {
        store.save(anna)
        val (account, sync) = account(checked = false)
        account.beforeSignIn()
        sync.run()
        assertEquals("business", account.otherBusiness.value)
        assertNull(server.find<Customer>("anna"))
        account.startAgainWith("business")
        sync.run()
        assertNull(server.find<Customer>("anna"))
        assertNull(account.otherBusiness.value)
        assertEquals(0, store.unsentCount())
    }

    @Test
    fun `a sign-out that the server did not hear of names the page for it`() = runBlocking {
        val (account, _) = account()
        val me = Me("a@example.test", "Hill", "Europe/London", Device("device-1", "Phone", "android", "2026-12-23T00:00:00Z"), 9, false, "https://x.test/account", "")
        store.put(Values.ME, wire.encodeToString(me))
        server.instead["POST /devices/device-1/remove"] = ArrayDeque(listOf(problem(503, "busy")))
        account.signOut(removeCopy = true)
        assertEquals("https://x.test/account", account.notTold.value)
        account.seenNotTold()
        assertNull(account.notTold.value)
    }

    /** What the server has after a restore: only what was there at `backupCounter`. */
    private fun restore(backup: Map<String, SmallServer.Row>, backupCounter: Long) {
        server.rows.clear()
        server.rows += backup
        server.generation = 2
        server.counter = backupCounter + 1
        server.restoredCounter = backupCounter
        server.calls.clear()
    }

    @Test
    fun `a draft that comes back keeps the prices it had`() = runBlocking {
        val tap = Price("tap", 1, "Tap", price = 10)
        server.put(tap)
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(Document("draft", 1, lines = listOf(lineFrom(tap, null, "l"))))
        sync.run()
        restore(backup, backupCounter)
        server.put(tap.copy(version = 2, price = 99))
        sync.run()
        val back = server.find<Document>("draft")?.lines?.single()
        assertEquals(PriceFrom.TYPED to 10L, back?.priceFrom to back?.price)
    }

    @Test
    fun `a draft that is kept as a new one keeps the prices it had`() = runBlocking {
        val tap = Price("tap", 1, "Tap", price = 10)
        val draft = Document("draft", 1, lines = listOf(lineFrom(tap, null, "l")))
        server.put(tap)
        server.put(draft)
        sync.run()
        server.put(draft, removed = true)
        store.save(draft.copy(about = "Mine"))
        sync.run()
        store.keepMine(entries().single().seq)
        sync.run()
        val new = server.rows.values.map { it.record }.filterIsInstance<Document>().single { it.id != "draft" }
        assertEquals("Mine", new.about)
        assertEquals(PriceFrom.TYPED to 10L, new.lines.single().priceFrom to new.lines.single().price)
    }

    @Test
    fun `the draft of a credit note comes back after its invoice`() = runBlocking {
        val invoice = Document("inv", 1, Kinds.INVOICE, States.ISSUED, number = "INV-0001")
        val backupCounter = server.counter
        val backup = server.rows.toMap()
        server.put(invoice)
        server.put(Document("note", 1, Kinds.CREDIT_NOTE, correctsId = "inv", reason = "Wrong size"))
        sync.run()
        restore(backup, backupCounter)
        sync.run()
        assertTrue("POST /documents/inv/credit" in server.calls)
        val waiting = entries().single()
        assertEquals("not_found", waiting.code) // the owner has not taken the invoice back yet
        assertEquals("note" to "Wrong size", wire.decodeFromString<CreditIn>(waiting.body.orEmpty()).run { id to reason })
        assertEquals("Wrong size", store.find<Document>(Kind.DOCUMENT, "note")?.reason)
        store.isBack("inv")
        assertFalse(entries().single().parked)
    }

    @Test
    fun `the mark of a lost document is offered when the document is back`() = runBlocking {
        val paid = Document("inv", 2, Kinds.INVOICE, States.PAID, number = "INV-0001")
        val backupCounter = server.counter
        val backup = server.rows.toMap()
        server.put(paid)
        sync.run()
        restore(backup, backupCounter)
        sync.run()
        assertEquals(listOf("POST /restore/documents"), server.calls.filter { it.startsWith("POST") })
        server.put(paid.copy(state = States.ISSUED))
        sync.run()
        sync.run()
        assertEquals(listOf("POST /restore/documents", "POST /restore/marks"), server.calls.filter { it.startsWith("POST") })
    }

    @Test
    fun `an old app asks once and then leaves the server alone until it is opened again`() = runBlocking {
        for (question in listOf("GET /changes", "PUT /customers/anna")) {
            server.instead[question] = ArrayDeque(List(20) { problem(426, "update_needed") })
        }
        store.save(anna)
        val courier = Courier(context, this, sync, { Outbox.nextTime(store.waitingNow()) }) { clock }
        withTimeoutOrNull(3_500) { courier.whileOpen() }
        assertEquals(1, server.calls.size)
        sync.run()
        assertEquals("not by a background job either", 1, server.calls.size)
        withTimeoutOrNull(500) { courier.whileOpen() }
        assertEquals(2, server.calls.size)
        assertEquals(1, entries().size)
    }

    @Test
    fun `an answer that cannot be read is like a lost one`() = runBlocking {
        store.save(anna)
        store.save(Price("tap", name = "Tap", price = 1))
        val strange = listOf("<html>", """{"id":[]}""", "")
        server.instead["PUT /customers/anna"] = ArrayDeque(strange.map { json(200, it) })
        repeat(strange.size) {
            sync.run()
            assertFalse(entries().single().parked)
            later()
        }
        assertEquals("the others went on", "Tap", server.find<Price>("tap")?.name)
        sync.run()
        assertEquals("Anna Cole", server.find<Customer>("anna")?.name)
        val online = Online(api(web, Vault(file)), store)
        server.instead["POST /restore/close"] = ArrayDeque(List(3) { json(200, "<html>") })
        assertEquals(Answer.NoSignal, online.closeCheck())
        assertNull("nothing unreadable is kept for the screens", store.value(Values.RESTORE))
    }

    @Test
    fun `an invoice draft that comes back names the quote it was made from`() = runBlocking {
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(Document("draft", 1, Kinds.INVOICE, fromQuoteId = "quote", lines = listOf(line)))
        sync.run()
        val now = checkNotNull(store.find<Document>(Kind.DOCUMENT, "draft"))
        assertNull("the server knows it already", wire.decodeFromString<DocumentIn>(now.forSaving(now)).fromQuoteId)
        restore(backup, backupCounter)
        server.instead["PUT /documents/draft"] = ArrayDeque(listOf(problem(503, "busy")))
        sync.run()
        store.changeDraft(now) { it.copy(notes = "Changed while it waited") }
        later()
        sync.run()
        val back = server.find<Document>("draft")
        assertEquals("quote" to "Changed while it waited", back?.fromQuoteId to back?.notes)
    }

    /** The same number as before the restore, with what somebody else wrote after it. */
    private suspend fun comeAgain(backup: Map<String, SmallServer.Row>, backupCounter: Long, vararg others: Kept) {
        restore(backup, backupCounter)
        others.forEach(server::put)
        sync.run()
        // What this phone had is offered first. Here the owner takes the server's.
        entries().forEach { store.discard(it.seq) }
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `a form that was open during a restore never overwrites the same version number`() = runBlocking {
        val tap = Price("tap", 1, "Tap", price = 10)
        val vat = TaxRate("vat", 1, "VAT", "20")
        val quote = Document("quote", 1, lines = listOf(line))
        val own = Profile("business", 1, address = "Old")
        val first = listOf(anna.copy(version = 1), tap, vat, quote, own)
        first.forEach(server::put)
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        val opened = listOf(
            anna.copy(version = 2, phone = "1"), tap.copy(version = 2, price = 11), vat.copy(version = 2, percent = "5"),
            quote.copy(version = 2, lines = listOf(line.copy(quantity = "4"))), own.copy(version = 2, remindQuoteDays = 2),
        )
        opened.forEach(server::put)
        sync.run()
        val theirs = listOf(
            anna.copy(version = 2, phone = "2"), tap.copy(version = 2, price = 12), vat.copy(version = 2, percent = "7"),
            quote.copy(version = 2, lines = listOf(line.copy(quantity = "5"))), own.copy(version = 2, remindQuoteDays = 7),
        )
        comeAgain(backup, backupCounter, *theirs.toTypedArray())
        store.save((opened[0] as Customer).copy(notes = "Mine"), opened[0])
        store.save((opened[1] as Price).copy(name = "Mine"), opened[1])
        store.save((opened[2] as TaxRate).copy(name = "Mine"), opened[2])
        store.changeDraft(opened[3] as Document) { it.copy(lines = listOf(line.copy(quantity = "9"))) }
        store.changeReminders(opened[4] as Profile, 3, 1)
        sync.run()
        assertEquals(List(5) { "changed_elsewhere" }, entries().map { it.code })
        for (record in theirs) assertEquals(record.forSaving(null), server.rows.getValue(record.id).record.forSaving(null))
    }

    @Test
    fun `a form that was open during a restore is saved when nothing changed in it`() = runBlocking {
        server.put(anna.copy(version = 1))
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(anna.copy(version = 2, phone = "1"))
        sync.run()
        val opened = checkNotNull(store.find<Customer>(Kind.CUSTOMER, "anna"))
        restore(backup, backupCounter)
        server.put(anna.copy(version = 5, phone = "1")) // the same words under another number
        sync.run()
        store.save(opened.copy(notes = "Mine"), opened)
        sync.run()
        assertEquals(emptyList<Any>(), entries())
        assertEquals("Mine", server.find<Customer>("anna")?.notes)
    }

    /** An edit waits here while a backup is put back and somebody else reaches the same version number. */
    private suspend fun editDuringRestore(sync: Sync) {
        server.put(anna.copy(version = 1))
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(anna.copy(version = 2, phone = "1"))
        sync.run()
        val opened = checkNotNull(store.find<Customer>(Kind.CUSTOMER, "anna"))
        store.save(opened.copy(notes = "Mine"), opened)
        assertEquals(2, entries().single().base)
        restore(backup, backupCounter)
        server.put(anna.copy(version = 2, phone = "Somebody else's"))
    }

    private suspend fun nothingWasOverwritten() {
        assertEquals("Somebody else's" to "", server.find<Customer>("anna")?.run { phone to notes })
        assertEquals("changed_elsewhere", entries().single().code)
        assertEquals("Mine", store.find<Customer>(Kind.CUSTOMER, "anna")?.notes)
        val change = server.calls.indexOfFirst { it.startsWith("PUT") }
        assertTrue("asked before it was sent", server.calls.indexOfFirst { it.startsWith("GET /changes") } in 0..<change)
    }

    @Test
    fun `after a sign-in a restore is noticed before anything is sent`() = runBlocking {
        file.content = signedIn()
        store.put(Values.BUSINESS, "business")
        val vault = Vault(file)
        val api = api(web, vault)
        val account = Account(store, vault, api) {}
        val sync = Sync(store, api, vault, { clock }, account)
        editDuringRestore(sync)
        vault.change { it.copy(session = null) } // the restore ended the sign-in
        sync.run()
        assertEquals(emptyList<String>(), server.calls)
        account.beforeSignIn()
        vault.change { signedIn(checked = false) }
        server.instead["GET /profile"] = ArrayDeque(listOf(json(200, Profile("business", 1).text())))
        sync.run()
        nothingWasOverwritten()
    }

    @Test
    fun `after a start of the app a restore is noticed before anything is sent`() = runBlocking {
        editDuringRestore(sync)
        db.close()
        open()
        server.instead["GET /changes"] = ArrayDeque(listOf(problem(503, "busy")))
        sync.run()
        assertEquals("nothing goes out while the question has no answer", 0, server.calls.count { it.startsWith("PUT") })
        later()
        sync.run()
        nothingWasOverwritten()
    }

    private val before = Profile("business", 1, "Hill Ltd", address = "Old Street", paymentWords = "Old account")
    private val after = before.copy(version = 2, address = "New Street", paymentWords = "New account")

    /** The backup is from before the new address and the new bank account. */
    private suspend fun restoreOlderDetails(waiting: suspend () -> Unit = {}) {
        server.put(before)
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(after)
        sync.run()
        waiting()
        restore(backup, backupCounter)
        open() // a restore ends the sign-in, so everything is asked for before it is sent
        sync.run()
    }

    @Test
    fun `payment words that a restore lost are kept for the owner, and the rest goes back`() = runBlocking {
        restoreOlderDetails()
        val now = server.find<Profile>("business")
        assertEquals("New Street" to "Old account", now?.address to now?.paymentWords)
        assertEquals(after.details, store.lostDetails().first())
        assertEquals("a sign-out warns about them", 1, store.unsentCount())
        assertEquals(emptyList<Any>(), entries())
        server.put(checkNotNull(now).copy(version = 3, paymentWords = "New account")) // typed again on another device
        sync.run()
        assertNull(store.lostDetails().first())
        server.put(now.copy(version = 4, paymentWords = "A third account"))
        sync.run()
        assertNull("a later change has nothing to do with the restore", store.lostDetails().first())
    }

    @Test
    fun `a change of the details that waited does not carry the lost ones`() = runBlocking {
        restoreOlderDetails { store.changeReminders(checkNotNull(store.profile().first()).value, 4, 1) }
        val now = checkNotNull(server.find<Profile>("business"))
        assertEquals(listOf("New Street", "Old account", 4), listOf(now.address, now.paymentWords, now.remindQuoteDays))
        assertEquals(after.details, store.lostDetails().first())
        assertEquals(emptyList<Any>(), entries())
    }

    @Test
    fun `AI is switched back to what the owner chose last`() = runBlocking {
        server.put(before.copy(aiOn = true))
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(before.copy(version = 2))
        sync.run()
        restore(backup, backupCounter)
        var asked = ""
        server.instead["POST /profile/ai"] = ArrayDeque(listOf(json(200, before.copy(version = 3).text())))
        server.meanwhile["POST /profile/ai"] = { asked = runBlocking { entries().single().body.orEmpty() } }
        sync.run()
        assertEquals("""{"on":false}""", asked)
        assertEquals(emptyList<Any>(), entries())
    }

    /** The claim that goes out when the backup has one state of a document and this phone a newer one. */
    private suspend fun markSentFor(document: Document, backup: String, here: String): LostMark {
        server.put(document.copy(version = 2, state = backup))
        val rows = server.rows.toMap()
        val backupCounter = server.counter
        server.put(document.copy(version = 3, state = here))
        sync.run()
        restore(rows, backupCounter)
        var sent = ""
        server.meanwhile["POST /restore/marks"] = { sent = runBlocking { entries().single().body.orEmpty() } }
        sync.run()
        assertEquals(emptyList<Any>(), entries())
        return wire.decodeFromString(sent)
    }

    @Test
    fun `a mark that was taken back is offered to the owner`() = runBlocking {
        val invoice = Document("inv", 1, Kinds.INVOICE, number = "INV-0001")
        assertEquals(LostMark("inv", "undo"), markSentFor(invoice, States.PAID, States.ISSUED))
    }

    @Test
    fun `declined here and accepted in the backup is offered to the owner`() = runBlocking {
        val quote = Document("quote", 1, number = "Q-0001")
        assertEquals(LostMark("quote", "declined"), markSentFor(quote, States.ACCEPTED, States.DECLINED))
    }

    @Test
    fun `accepted here and declined in the backup is offered to the owner`() = runBlocking {
        val quote = Document("quote", 1, number = "Q-0001")
        assertEquals(LostMark("quote", "accepted"), markSentFor(quote, States.DECLINED, States.ACCEPTED))
    }

    @Test
    fun `a quote that is joined to its invoice later is no conflict and no second question`() = runBlocking {
        val backup = server.rows.toMap()
        val backupCounter = server.counter
        server.put(Document("draft", 1, Kinds.INVOICE, fromQuoteId = "quote", lines = listOf(line)))
        sync.run()
        restore(backup, backupCounter)
        sync.run()
        // The server waits for the quote: the first answer names none.
        val alone = checkNotNull(server.find<Document>("draft")).copy(fromQuoteId = null)
        server.put(alone)
        sync.run()
        val opened = checkNotNull(store.find<Document>(Kind.DOCUMENT, "draft"))
        assertNull(opened.fromQuoteId)
        server.put(alone.copy(fromQuoteId = "quote")) // joined, with the same version
        sync.run()
        store.changeDraft(opened) { it.copy(notes = "Mine") } // a sheet that was open meanwhile
        assertEquals("quote", store.find<Document>(Kind.DOCUMENT, "draft")?.fromQuoteId)
        sync.run()
        assertEquals(emptyList<Any>(), entries())
        assertEquals("Mine", server.find<Document>("draft")?.notes)
        assertEquals(emptyList<String>(), server.calls.filter { it.startsWith("POST") })
    }
}
