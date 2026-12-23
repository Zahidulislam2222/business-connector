package com.mehzsolution.businessconnector

import android.content.Context
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.swipeDown
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.ComposeTimeoutException
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.filterToOne
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDialog
import androidx.compose.ui.test.isEnabled
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.junit4.StateRestorationTester
import androidx.compose.ui.test.junit4.accessibility.enableAccessibilityChecks
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.test.printToString
import androidx.compose.ui.test.tryPerformAccessibilityChecks
import androidx.test.core.app.ApplicationProvider
import androidx.work.Configuration
import androidx.work.WorkManager
import com.mehzsolution.businessconnector.data.Entry
import com.mehzsolution.businessconnector.data.FileRow
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.data.text
import com.mehzsolution.businessconnector.net.SignIn
import com.mehzsolution.businessconnector.rules.Approval
import com.mehzsolution.businessconnector.rules.BusinessWords
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.rules.CustomerWords
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Heard
import com.mehzsolution.businessconnector.rules.HeardLine
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.Line
import com.mehzsolution.businessconnector.rules.Op
import com.mehzsolution.businessconnector.rules.PriceFrom
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.Restore
import com.mehzsolution.businessconnector.rules.RestoreCheck
import com.mehzsolution.businessconnector.rules.NumberState
import com.mehzsolution.businessconnector.rules.RestoreState
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.rules.details
import com.mehzsolution.businessconnector.rules.hex
import com.mehzsolution.businessconnector.rules.sha256
import com.mehzsolution.businessconnector.rules.wire
import com.mehzsolution.businessconnector.ui.AppScreens
import com.mehzsolution.businessconnector.ui.Approved
import com.mehzsolution.businessconnector.ui.Approver
import com.mehzsolution.businessconnector.ui.Entrance
import com.mehzsolution.businessconnector.ui.LocalApprover
import com.mehzsolution.businessconnector.ui.LocalEntrance
import com.mehzsolution.businessconnector.ui.LocalServices
import com.mehzsolution.businessconnector.ui.rememberOpened
import com.mehzsolution.businessconnector.ui.theme.AppTheme
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** Key screens, drawn for real and looked at the way TalkBack does. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xxhdpi")
class ScreensTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val web = MockWebServer()
    private val server = SmallServer()
    private val approvals = mutableListOf<List<String>>()

    private val approver = object : Approver {
        override suspend fun approve(words: String, command: String, target: String, fingerprint: String): Approved {
            approvals += listOf(command, target, fingerprint)
            return Approved.Yes(Approval(fingerprint, "7c1a4cbb-0c0e-4a7e-9a74-9f0f0e6f6d2e", "sig"))
        }
    }
    private val entrance = object : Entrance {
        override var answer: SignIn.Result? = null
        override val opening = false

        override fun signIn() = Unit
    }

    @Before
    fun start() {
        if (!WorkManager.isInitialized()) WorkManager.initialize(context, Configuration.Builder().build())
        web.dispatcher = server
        web.start()
        rule.enableAccessibilityChecks()
    }

    @After fun stop() = web.close()

    private fun show(signedIn: Boolean = true, vararg records: Kept): Services {
        val services = Services(
            context, web.url("/").toString().trimEnd('/'), "x:/back",
            MemoryFile(if (signedIn) signedIn() else com.mehzsolution.businessconnector.net.Secrets()), PcKey(),
        )
        runBlocking {
            if (signedIn) services.store.put(Values.BUSINESS, "business")
            records.forEach(server::put)
            if (signedIn) services.sync.run()
        }
        rule.setContent {
            CompositionLocalProvider(
                LocalServices provides services, LocalApprover provides approver, LocalEntrance provides entrance,
            ) { AppTheme { AppScreens() } }
        }
        // The first screen waits for the database, which "idle" does not know about.
        waitUntil("the first screen") {
            rule.onAllNodes(SemanticsMatcher.keyIsDefined(SemanticsProperties.Text)).fetchSemanticsNodes().isNotEmpty()
        }
        return services
    }

    private fun waitFor(text: String) =
        waitUntil(text) { rule.onAllNodesWithText(text, substring = true).fetchSemanticsNodes().isNotEmpty() }

    /** Says what was on the screen when it takes too long. */
    private fun waitUntil(what: String, ready: () -> Boolean) = try {
        rule.waitUntil(WAIT) { ready() }
    } catch (late: ComposeTimeoutException) {
        throw AssertionError("still not: $what\n" + rule.onAllNodes(isRoot()).printToString(maxDepth = 40), late)
    }

    private fun scrollTo(text: String) {
        if (rule.onAllNodesWithText(text, substring = true).fetchSemanticsNodes().isEmpty()) {
            rule.onNode(hasScrollAction()).performScrollToNode(hasText(text, substring = true))
        }
        waitFor(text)
    }

    private fun check() = rule.onNode(isRoot()).tryPerformAccessibilityChecks()

    private val own = Profile("business", 2, legalName = "Hill Plumbing Ltd", address = "2 Mill Lane", taxNumber = "GB123456789", paymentWords = "Bank transfer", aiAgreed = true, aiOn = true)
    private val draft = Document(
        "quote", 1, madeBy = "ai", customerId = "anna", about = "New tap", fingerprint = "f".repeat(64), currency = "GBP",
        customer = CustomerWords("Anna Cole", address = "9 High Street"), business = BusinessWords("Hill Plumbing Ltd"),
        lines = listOf(
            Line("one", "Kitchen tap", "each", "2", PriceFrom.LIST, 8950, "tap", taxName = "VAT", taxPercent = "20", amount = 17900, net = 17900, newerPrice = 9900),
            Line("two", "Take away old pipe", "", "1", PriceFrom.NONE),
        ),
        net = 17900, tax = 3580, total = 21480, complete = false, missing = listOf("line_without_price"),
        heard = Heard("two kitchen taps and one old pipe", "Anna", doubts = listOf("The old pipe has no price in your list."),
            lines = listOf(HeardLine("one", "two kitchen taps", true, false), HeardLine("two", "one old pipe", false, true))),
    )

    @Test
    fun `the first start explains and offers only the sign-in`() {
        show(signedIn = false)
        waitFor("From a spoken note to a quote")
        rule.onNodeWithText("Sign in").assertIsEnabled()
        check()
    }

    @Test
    fun `pulling down brings what another device changed`() {
        val invoice = draft.copy(
            id = "invoice", kind = "invoice", state = States.ISSUED, number = "INV-0001", issuedOn = "2026-12-01", dueOn = "2026-12-31",
        )
        show(true, own, Customer("anna", 1, "Anna Cole"), invoice)
        rule.onNodeWithText("Documents").performClick()
        waitFor("Issued, not paid yet")
        server.put(invoice.copy(version = 2, state = States.PAID, number = "INV-0001"))
        rule.onNodeWithText("All").performClick()
        rule.onNode(hasScrollAction() and hasAnyDescendant(hasText("Invoice INV-0001"))).performTouchInput { swipeDown() }
        waitUntil("paid") { rule.onAllNodesWithText("Issued, not paid yet").fetchSemanticsNodes().isEmpty() }
        waitFor("Paid")
    }

    @Test
    fun `an AI draft shows what was heard, what is unsure and what is missing`() {
        show(true, own, Customer("anna", 1, "Anna Cole"), draft)
        waitFor("New tap")
        check()
        rule.onNodeWithText("New tap").performClick()
        waitFor("Made by AI. Check every line.")
        rule.onNodeWithText("The old pipe has no price in your list.").assertIsDisplayed()
        check()
        scrollTo("Use £99.00")
        scrollTo("AI is not sure about this line.")
        scrollTo("Not in your price list")
        scrollTo("Still needed before you can issue it:")
        scrollTo("£214.80")
        check()
    }

    @Test
    fun `a changed line gives a sum that is not final until the server answers`() {
        val services = show(true, own, Customer("anna", 1, "Anna Cole"), draft)
        waitFor("New tap")
        server.instead["PUT /documents/quote"] = ArrayDeque(List(9) { problem(500, "our_side") })
        rule.onNodeWithText("New tap").performClick()
        waitFor("Made by AI")
        scrollTo("Take away old pipe")
        rule.onNodeWithText("Take away old pipe").performClick()
        waitFor("Price in £")
        rule.onNode(hasSetTextAction() and hasText("Price in £")).performTextInput("15")
        rule.onAllNodes(hasScrollAction())[1].performScrollToNode(hasText("Done"))
        rule.onNodeWithText("Done").performClick()
        waitUntil("saved") { runBlocking { services.store.waitingNow().isNotEmpty() } }
        scrollTo("Not final yet")
        scrollTo("£229.80")
    }

    private fun setText(label: String, text: String) =
        rule.onNode(hasSetTextAction() and hasText(label)).performTextReplacement(text)

    private fun tapDone() {
        rule.onAllNodes(hasScrollAction())[1].performScrollToNode(hasText("Done"))
        rule.onNodeWithText("Done").performClick()
    }

    @Test
    fun `a change from another device while a line is open is not overwritten and both prices are shown`() {
        val services = show(true, own, Customer("anna", 1, "Anna Cole"), draft)
        waitFor("New tap")
        rule.onNodeWithText("New tap").performClick()
        waitFor("Made by AI")
        scrollTo("Kitchen tap")
        rule.onNodeWithText("Kitchen tap").performClick()
        waitFor("Quantity")
        val dearer = draft.lines[0].copy(priceFrom = PriceFrom.TYPED, itemId = null, price = 12000, newerPrice = null)
        server.put(draft.copy(version = 2, lines = listOf(dearer, draft.lines[1])))
        runBlocking { services.sync.run() }
        setText("Quantity", "3")
        tapDone()
        waitUntil("saved") { runBlocking { services.store.waitingNow().isNotEmpty() } }
        runBlocking { services.sync.run() }
        assertEquals(12000L, server.find<Document>("quote")?.lines?.first()?.price)
        scrollTo("Look at it")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("Mine: 3 × £89.50 Kitchen tap, VAT 20%")
        waitFor("Theirs: 2 × £120.00 Kitchen tap, VAT 20%")
    }

    @Test
    fun `title and notes that were open are not written over another device's`() {
        val services = show(true, own, Customer("anna", 1, "Anna Cole"), draft)
        waitFor("New tap")
        rule.onNodeWithText("New tap").performClick()
        waitFor("Made by AI")
        scrollTo("New tap")
        rule.onNodeWithText("New tap").performClick()
        waitFor("Done")
        server.put(draft.copy(version = 2, about = "Two taps"))
        runBlocking { services.sync.run() }
        setText("Notes", "Ring first")
        tapDone()
        waitUntil("sent") { server.find<Document>("quote")?.notes == "Ring first" }
        val saved = server.find<Document>("quote")
        assertEquals("Two taps" to "Ring first", saved?.about to saved?.notes)
    }

    @Test
    fun `an invoice that comes back names its quote, and a refusal says what to do first`() {
        val invoice = draft.copy(
            id = "inv", kind = Kinds.INVOICE, state = States.ISSUED, number = "INV-0001", issuedOn = "2026-12-20",
            fromQuoteId = "quote", lines = draft.lines.take(1),
        )
        val quote = invoice.copy(id = "quote", kind = Kinds.QUOTE, number = "Q-0007", fromQuoteId = null)
        fun check(of: Document) = RestoreCheck(
            "check-${of.id}", "document", of.id, of.number.orEmpty(), null, "A device still has this document.",
            "b".repeat(64), Restore.lostDocument(of),
        )
        fun asked(vararg checks: RestoreCheck) = server.instead.set(
            "GET /restore", ArrayDeque(List(9) { json(200, wire.encodeToString(RestoreState(7, checksOpen = true, checks = checks.toList()))) }),
        )
        asked(check(invoice))
        server.instead["POST /restore/checks/check-inv"] = ArrayDeque(
            listOf("quote_missing", "other_draft", "unsupported_currency").map { problem(409, it) },
        )
        val services = show(true, own)
        waitFor("The server was put back from a backup.")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("INV-0001")
        rule.onNodeWithText("Look at all of it").performClick()
        waitFor("Made from a quote.")
        for (words in listOf("Decide on the quote first.", "Discard that draft first", "does not support the currency")) {
            rule.onNodeWithText("Take it back").performScrollTo().performClick()
            waitFor(words)
        }
        asked(check(invoice), check(quote))
        runBlocking { services.sync.run() }
        waitFor("From quote Q-0007")
    }

    private val ready = draft.copy(lines = draft.lines.take(1), missing = emptyList(), complete = true, madeBy = "owner")

    @Test
    fun `lost payment words stop the next invoice until the owner approves them again`() {
        val services = show(true, own, Customer("anna", 1, "Anna Cole"), ready)
        val lost = own.copy(paymentWords = "The new account").details
        runBlocking { services.store.put(Values.LOST_DETAILS, wire.encodeToString(lost)) }
        waitFor("1 thing needs your decision")
        scrollTo("New tap")
        rule.onNodeWithText("New tap").performClick()
        waitFor("Look and issue")
        rule.onNodeWithText("Look and issue").performClick()
        waitFor("the server has older payment words")
        rule.onNodeWithText("Issue").assertIsNotEnabled()
        rule.onNodeWithText("Needs you").performClick()
        waitFor("Mine: The new account")
        waitFor("Theirs: Bank transfer")
        check()
        val sent = "PUT /profile"
        val asks = ""","fingerprint":"${"c".repeat(64)}","fields":["payment_words"]"""
        server.instead[sent] = ArrayDeque(listOf(problem(428, "approval_needed", asks)))
        rule.onNodeWithText("Use mine again").performScrollTo().performClick()
        waitFor("You approve exactly this")
        waitFor("The new account")
        rule.onNodeWithText("Approve").performClick()
        waitFor("Nothing needs you.")
        assertEquals(listOf(listOf("details", "profile", "c".repeat(64))), approvals)
        assertEquals("The new account", server.find<Profile>("business")?.paymentWords)
        assertEquals(own.legalName, server.find<Profile>("business")?.legalName)
        assertEquals(null, runBlocking { services.store.value(Values.LOST_DETAILS) })
        server.instead["GET /documents/quote"] = ArrayDeque(List(2) { json(200, ready.text()) })
        rule.onNodeWithContentDescription("Back").performClick()
        waitFor("This is the whole paper")
        rule.onNodeWithText("Issue").assertIsEnabled()
    }

    @Test
    fun `lost payment words can be left to the server`() {
        val services = show(true, own)
        runBlocking { services.store.put(Values.LOST_DETAILS, wire.encodeToString(own.copy(taxNumber = "GB1").details)) }
        waitFor("1 thing needs your decision")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("Mine: GB1")
        rule.onNodeWithText("Take theirs").performScrollTo().performClick()
        waitFor("are forgotten")
        rule.onAllNodesWithText("Take theirs").filterToOne(hasAnyAncestor(isDialog()) and hasClickAction()).performClick()
        waitFor("Nothing needs you.")
        assertEquals(0, server.calls.count { it.startsWith("PUT") })
    }

    /** Opens the question about a mark, where the server has the document in the state `there`. */
    private fun askAbout(mark: String, there: String, kind: String = Kinds.QUOTE) {
        val check = RestoreCheck("check", "mark", "doc", "No-0001", mark, "words that no owner has to read")
        val open = RestoreState(7, checksOpen = true, checks = listOf(check))
        server.instead["GET /restore"] = ArrayDeque(List(9) { json(200, wire.encodeToString(open)) })
        val closed = wire.encodeToString(RestoreState(7))
        server.instead["POST /restore/checks/check"] = ArrayDeque(listOf(json(200, closed)))
        // From the answer on the server says "closed" to everybody, also to the sync that follows.
        server.meanwhile["POST /restore/checks/check"] = {
            server.instead["GET /restore"] = ArrayDeque(List(9) { json(200, closed) })
        }
        show(true, own, ready.copy(id = "doc", kind = kind, state = there, number = "No-0001", pdfId = "pdf"))
        waitFor("The server was put back from a backup.")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("No-0001")
    }

    private fun answer(yes: String) {
        assertEquals(0, rule.onAllNodesWithText("no owner has to read", substring = true).fetchSemanticsNodes().size)
        check()
        rule.onNodeWithText(yes).performScrollTo().performClick()
        waitUntil("decided") { "POST /restore/checks/check" in server.calls }
        waitFor("Nothing needs you.")
    }

    @Test
    fun `a mark that was taken back has its own question`() {
        askAbout("undo", States.PAID, Kinds.INVOICE)
        waitFor("A phone or PC says that you took that back later.")
        waitFor("No, the backup is right")
        answer("Yes, I took it back")
    }

    @Test
    fun `declined here and accepted on the server is asked in full`() {
        askAbout("declined", States.ACCEPTED)
        waitFor("marked as accepted on the server. One of your devices says that it was declined. Is that right?")
        waitFor("No, the backup is right")
        answer("Yes, this is right")
    }

    @Test
    fun `accepted here and declined on the server is asked in full`() {
        askAbout("accepted", States.DECLINED)
        waitFor("marked as declined on the server. One of your devices says that it was accepted. Is that right?")
        answer("Yes, this is right")
    }

    @Test
    fun `a mark that the server lost is asked in the app's own words`() {
        askAbout("paid", States.ISSUED, Kinds.INVOICE)
        waitFor("One of your devices says that this invoice was paid. Is that right?")
        waitFor("No, leave it out")
        answer("Yes, this is right")
    }

    @Test
    fun `a paper that waits for a decision after a restore names the way to it`() {
        val waits = ready.copy(missing = listOf("restore_check_open"), complete = false)
        show(true, own, Customer("anna", 1, "Anna Cole"), waits)
        waitFor("New tap")
        server.instead["GET /documents/quote"] = ArrayDeque(List(2) { json(200, waits.text()) })
        rule.onNodeWithText("New tap").performClick()
        waitFor("Look and issue")
        rule.onNodeWithText("Look and issue").performClick()
        waitFor("Decide on this document, or on its quote, under Needs you first.")
        rule.onNodeWithText("Issue").assertIsNotEnabled()
        rule.onNodeWithText("Needs you").performClick()
        waitFor("Nothing needs you.")
        server.instead["GET /documents/quote"] = ArrayDeque(List(2) { json(200, ready.text()) })
        rule.onNodeWithContentDescription("Back").performClick()
        waitUntil("asked again") {
            rule.onAllNodesWithText("Decide on this document", substring = true).fetchSemanticsNodes().isEmpty()
        }
        waitUntil("ready") { rule.onAllNodes(hasText("Issue") and isEnabled()).fetchSemanticsNodes().isNotEmpty() }
    }

    @Test
    fun `a document that the server has already is never issued again`() {
        val services = show(true, own)
        val claim = Entry(
            record = "restore:inv", op = Op.OTHER, method = "POST", path = "/restore/documents", body = null, base = null,
            gives = Values.RESTORE, parked = true, code = "already_there",
        )
        runBlocking { services.store.db.outbox().add(claim) }
        waitFor("1 thing needs your decision")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("The server already has this document as issued. Compare its number")
        assertEquals(0, rule.onAllNodesWithText("Issue it again", substring = true).fetchSemanticsNodes().size)
    }

    @Test
    fun `a sign-out without a signal says where the phone can be removed`() {
        val services = show(true, own)
        waitFor("No open jobs")
        server.instead["POST /devices/device-1/remove"] = ArrayDeque(listOf(problem(503, "busy")))
        services.scope.launch { services.account.signOut(removeCopy = true) }
        waitFor("Signed out on this phone only")
        waitFor("Open the Account page in the browser and remove this phone there.")
        check()
        rule.onNodeWithText("Close").performClick()
        waitFor("From a spoken note to a quote")
    }

    @Test
    fun `issuing signs the fingerprint that was on the screen`() {
        val ready = draft.copy(lines = draft.lines.take(1), missing = emptyList(), complete = true, madeBy = "owner")
        show(true, own, Customer("anna", 1, "Anna Cole"), ready)
        waitFor("New tap")
        val fresh = ready.copy(fingerprint = "a".repeat(64))
        server.instead["GET /documents/quote"] = ArrayDeque(List(2) { json(200, fresh.text()) })
        val issued = fresh.copy(version = 2, state = States.ISSUED, number = "Q-0001", issuedOn = "2026-12-23", dueOn = "2027-01-22")
        server.instead["POST /documents/quote/issue"] = ArrayDeque(listOf(lost(), json(200, issued.text())))
        rule.onNodeWithText("New tap").performClick()
        waitFor("Look and issue")
        rule.onNodeWithText("Look and issue").performClick()
        waitFor("This is the whole paper")
        check()
        rule.waitUntil(WAIT) { runCatching { rule.onNodeWithText("Issue").assertIsEnabled() }.isSuccess }
        rule.onNodeWithText("Issue").performClick()
        waitFor("Quote Q-0001")
        assertEquals(listOf(listOf("issue", "quote", "a".repeat(64))), approvals)
        assertEquals("a lost answer is asked for again", 2, server.calls.count { it == "POST /documents/quote/issue" })
        scrollTo("The PDF is being made.")
        check()
    }

    @Test
    fun `changed payment details must be ticked before issuing`() {
        val ready = draft.copy(lines = draft.lines.take(1), missing = emptyList(), detailsChanged = true)
        show(true, own, ready)
        server.instead["GET /documents/quote"] = ArrayDeque(List(2) { json(200, ready.text()) })
        waitFor("New tap")
        rule.onNodeWithText("New tap").performClick()
        waitFor("Look and issue")
        rule.onNodeWithText("Look and issue").performClick()
        waitFor("This is the whole paper")
        rule.onNodeWithText("Issue").assertIsNotEnabled()
        scrollTo("I checked these details.")
        rule.onNodeWithText("I checked these details. They are right.").performClick()
        rule.onNodeWithText("Issue").assertIsEnabled()

        val other = ready.copy(fingerprint = "e".repeat(64), business = ready.business.copy(paymentWords = "Another account"))
        server.instead["GET /documents/quote"] = ArrayDeque(List(2) { json(200, other.text()) })
        server.instead["POST /documents/quote/issue"] = ArrayDeque(listOf(problem(409, "changed_elsewhere")))
        rule.onNodeWithText("Issue").performClick()
        waitFor("Another account")
        rule.onNodeWithText("Issue").assertIsNotEnabled()
    }

    @Test
    fun `a form keeps the version it was opened with when the phone is turned`() {
        val turned = StateRestorationTester(rule)
        var known by mutableStateOf(Customer("anna", 1, "Anna Cole"))
        var opened: Customer? = null
        turned.setContent { opened = rememberOpened(Kind.CUSTOMER, known) }
        known = Customer("anna", 2, "Changed on the PC")
        turned.emulateSavedInstanceStateRestore()
        assertEquals(Customer("anna", 1, "Anna Cole"), opened)
    }

    @Test
    fun `a note is saved with the photo that was still being made smaller`() {
        val services = show(true, own)
        waitFor("No open jobs")
        rule.onNodeWithText("Type a note").performClick()
        waitFor("What is the job?")
        rule.onNode(hasSetTextAction() and hasText("What is the job?")).performTextReplacement("Two taps")
        val note = runBlocking { services.store.db.notes().all().single().id }
        val ready = CompletableDeferred<Unit>()
        services.photos.begin(services.scope) {
            ready.await()
            services.store.files.note("late.jpg").writeBytes(byteArrayOf(1))
            val row = FileRow("late", "photo", "late.jpg", hex(sha256(byteArrayOf(1))), 1)
            services.store.addFile(row, { it.copy(photoIds = listOf("late")) }, note)
        }
        waitFor("Adding the photo")
        rule.onNodeWithText("Save note").performClick()
        ready.complete(Unit)
        waitFor("Speak a note")
        rule.waitUntil(WAIT) { runBlocking { services.store.db.notes().all().isEmpty() } }
        val saved = runBlocking { services.store.find<Capture>(Kind.CAPTURE, note) }
        assertEquals(listOf("late"), saved?.photoIds)
    }

    @Test
    fun `two versions are shown side by side`() {
        val services = show(true, own, Customer("anna", 1, "Anna Cole"))
        server.put(Customer("anna", 2, "Anna Coleman"))
        runBlocking {
            services.store.save(Customer("anna", 1, "Anne Cole"))
            services.sync.run()
        }
        waitFor("1 thing needs your decision")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("Mine: Anne Cole")
        rule.onNodeWithText("Theirs: Anna Coleman").assertIsDisplayed()
        check()
        rule.onNodeWithText("Keep mine").performClick()
        waitFor("Nothing needs you.")
        runBlocking { services.sync.run() }
        assertEquals("Anne Cole", server.find<Customer>("anna")?.name)
    }

    @Test
    fun `a lost document is shown whole before it is taken back with the unlock`() {
        val whole = draft.copy(
            state = States.ISSUED, number = "Q-0009", issuedOn = "2026-12-20", dueOn = "2027-01-19",
            lines = draft.lines.take(1), notes = "Ring the bell", business = own.asWords(),
        )
        val check = RestoreCheck(
            "check", "document", "quote", "Q-0009", null, "A device still has this document.", "b".repeat(64),
            Restore.lostDocument(whole), listOf("\u2603"),
        )
        val open = RestoreState(7, checksOpen = true, checks = listOf(check))
        server.instead["GET /restore"] = ArrayDeque(List(9) { json(200, wire.encodeToString(open)) })
        val done = json(200, wire.encodeToString(RestoreState(7)))
        server.instead["POST /restore/checks/check"] = ArrayDeque(listOf(done))
        show(true, own)
        waitFor("The server was put back from a backup.")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("The PDF shows these letters as a box: \u2603")
        assertEquals(0, rule.onAllNodesWithText("Take it back").fetchSemanticsNodes().size)
        rule.onNodeWithText("Look at all of it").performClick()
        for (words in listOf("VAT GB123456789", "9 High Street", "Kitchen tap", "£214.80", "Ring the bell", "Bank transfer")) {
            waitFor(words)
        }
        check()
        rule.onNodeWithText("Take it back").performScrollTo().performClick()
        rule.waitUntil(WAIT) { "POST /restore/checks/check" in server.calls }
        assertEquals(listOf(listOf("restore", "check", "b".repeat(64))), approvals)
    }

    @Test
    fun `the suggested last number counts the papers that wait`() {
        val whole = draft.copy(state = States.ISSUED, number = "Q-0009", issuedOn = "2026-12-20", dueOn = "2027-01-19", lines = draft.lines.take(1), business = own.asWords())
        val check = RestoreCheck("check", "document", "quote", "Q-0009", null, "A device still has this document.", "b".repeat(64), Restore.lostDocument(whole))
        val open = RestoreState(7, checksOpen = true, numbers = listOf(NumberState("quote", "Q-", 4, false)), checks = listOf(check))
        server.instead["GET /restore"] = ArrayDeque(List(9) { json(200, wire.encodeToString(open)) })
        show(true, own)
        waitFor("The server was put back from a backup.")
        rule.onNodeWithText("Look at it").performClick()
        waitFor("Confirm your last numbers")
        waitUntil("9 and not 3") { rule.onAllNodesWithText("9").fetchSemanticsNodes().isNotEmpty() }
    }

    @Test
    fun `letters that the PDF cannot print are named`() {
        val strange = draft.copy(lines = draft.lines.take(1), missing = listOf("letters_not_printable"), cannotPrint = listOf("\u2603"))
        show(true, own, Customer("anna", 1, "Anna Cole"), strange)
        waitFor("New tap")
        rule.onNodeWithText("New tap").performClick()
        scrollTo("The PDF cannot print these letters. Please take them out: \u2603")
    }

    @Test
    fun `a typed note is written down with every letter`() {
        val services = show(true, own)
        waitFor("No open jobs")
        rule.onNodeWithText("Type a note").performClick()
        waitFor("What is the job?")
        rule.onNode(hasSetTextAction() and hasText("What is the job?")).performTextReplacement("Two taps for Anna")
        rule.waitUntil(WAIT) {
            runBlocking { services.store.db.notes().all().singleOrNull()?.text == "Two taps for Anna" }
        }
        check()
        rule.onNodeWithText("Save note").performClick()
        rule.waitUntil(WAIT) { runBlocking { services.store.db.notes().all().isEmpty() } }
        runBlocking { services.sync.run() }
        assertTrue(server.rows.values.any { (it.record as? Capture)?.text == "Two taps for Anna" })
    }

    @Test
    @Config(qualifiers = "w411dp-h891dp-night-xxhdpi", fontScale = 2f)
    fun `large text in the dark keeps every action within reach`() {
        show(true, own, Customer("anna", 1, "Anna Cole"), draft)
        waitFor("New tap")
        rule.onNodeWithText("Speak a note").assertIsDisplayed()
        check()
        rule.onNodeWithText("New tap").performClick()
        waitFor("Look and issue")
        rule.onNodeWithText("Look and issue").assertIsDisplayed()
        check()
    }

    @Test
    @Config(qualifiers = "w891dp-h411dp-land-xxhdpi")
    fun `a wide window has its places at the side`() {
        show(true, own, Customer("anna", 1, "Anna Cole"))
        waitFor("Speak a note")
        rule.onNodeWithText("Customers").performClick()
        waitFor("Anna Cole")
        check()
    }

    @Test
    fun `signed out keeps the copy and offers the sign-in`() {
        val services = show(true, own, Customer("anna", 1, "Anna Cole"))
        services.vault.change { it.copy(session = null) }
        waitFor("You are signed out.")
        rule.onNodeWithText("Customers").performClick()
        waitFor("Anna Cole")
        check()
    }

    @Test
    fun `only the two addresses of the server's page lead back into the app`() {
        val signIn = show(signedIn = false).signIn
        for (good in listOf("x:/back?code=a&state=b", "com.mehzsolution.businessconnector://back?code=a&state=b")) {
            assertTrue(good, signIn.isWayBack(Uri.parse(good)))
        }
        for (bad in listOf("x:/back/more?code=a", "com.mehzsolution.businessconnector://other?code=a", "https://a.example/back")) {
            assertFalse(bad, signIn.isWayBack(Uri.parse(bad)))
        }
    }

    private fun Profile.asWords() =
        BusinessWords(legalName, address = address, taxLabel = "VAT", taxNumber = taxNumber, paymentWords = paymentWords)

    private companion object {
        const val WAIT = 20_000L
    }
}
