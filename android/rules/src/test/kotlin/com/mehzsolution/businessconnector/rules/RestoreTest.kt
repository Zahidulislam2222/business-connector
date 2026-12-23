package com.mehzsolution.businessconnector.rules

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RestoreTest {
    private val anna = Customer("anna", 2, "Anna Cole")
    private val quote = Document("q", 3, state = States.ISSUED, number = "Q-0001", total = 5)

    private fun compare(held: Held, vararg now: Kept) =
        Restore.compare(listOf(held), now.associate { it.id to Held(it, 5) }, restoredCounter = 10)

    @Test
    fun `what the backup had and is missing now was removed on purpose`() {
        assertEquals(emptyList<SendBack>(), compare(Held(anna, 10)))
        assertEquals(emptyList<SendBack>(), compare(Held(quote, 9)))
    }

    @Test
    fun `later records come back as new, later changes as changes`() {
        assertEquals(listOf(SendBack.AsNew(anna)), compare(Held(anna, 11)))
        assertEquals(listOf(SendBack.AsNew(anna)), compare(Held(anna, Held.ANSWERED)))
        assertEquals(listOf(SendBack.AsChange(anna, 1)), compare(Held(anna, 11), anna.copy(version = 1, name = "A")))
        assertEquals(emptyList<SendBack>(), compare(Held(anna, 11), anna.copy(version = 1)))
    }

    @Test
    fun `what another device changed after the restore is never overwritten`() {
        val there = mapOf("anna" to Held(anna.copy(version = 2, name = "A"), 11))
        val back = Restore.compare(listOf(Held(anna, 12)), there, restoredCounter = 10)
        assertEquals(listOf(SendBack.AsConflict(anna)), back)
        val draft = Document("d", 2, about = "Tap")
        val changed = mapOf("d" to Held(draft.copy(about = "Pipe"), 11))
        assertEquals(listOf(SendBack.AsConflict(draft)), Restore.compare(listOf(Held(draft, 12)), changed, 10))
        val same = mapOf("anna" to Held(anna, 11))
        assertEquals(emptyList<SendBack>(), Restore.compare(listOf(Held(anna, 12)), same, 10))
    }

    @Test
    fun `issued documents and marks go to the owner's check`() {
        assertEquals(listOf(SendBack.AsLostDocument(quote)), compare(Held(quote, 11)))
        val draft = quote.copy(state = States.DRAFT, number = null)
        assertEquals(listOf(SendBack.AsLostDocument(quote)), compare(Held(quote, 11), draft))
        val accepted = quote.copy(state = States.ACCEPTED)
        assertEquals(listOf(SendBack.AsLostMark(accepted, "accepted")), compare(Held(accepted, 11), quote))
        val invoiced = quote.copy(state = States.INVOICED)
        assertEquals(listOf(SendBack.AsLostMark(invoiced, "accepted")), compare(Held(invoiced, 11), quote))
        assertEquals(emptyList<SendBack>(), compare(Held(quote, 11), quote))
    }

    @Test
    fun `a mark that was taken back is taken back again, but not somebody's new one`() {
        for (state in listOf(States.ACCEPTED, States.DECLINED, States.PAID)) {
            val marked = quote.copy(state = state)
            assertEquals(listOf(SendBack.AsLostMark(quote, "undo")), compare(Held(quote, 11), marked))
            assertEquals("in the backup too", emptyList<SendBack>(), compare(Held(quote, 9), marked))
            val since = mapOf("q" to Held(marked, 11))
            assertEquals("marked after the restore", emptyList<SendBack>(), Restore.compare(listOf(Held(quote, 12)), since, 10))
        }
        assertEquals(emptyList<SendBack>(), compare(Held(quote, 11), quote.copy(state = States.INVOICED)))
    }

    @Test
    fun `another answer to a quote than the backup's goes to the owner`() {
        fun quote(state: String) = quote.copy(state = state)
        val cases = listOf(
            Triple(States.DECLINED, States.ACCEPTED, "declined"),
            Triple(States.ACCEPTED, States.DECLINED, "accepted"),
            Triple(States.INVOICED, States.DECLINED, "accepted"),
        )
        for ((held, there, mark) in cases) {
            assertEquals(listOf(SendBack.AsLostMark(quote(held), mark)), compare(Held(quote(held), 11), quote(there)))
            assertEquals("in the backup too", emptyList<SendBack>(), compare(Held(quote(held), 9), quote(there)))
            val since = mapOf("q" to Held(quote(there), 11))
            assertEquals("answered since", emptyList<SendBack>(), Restore.compare(listOf(Held(quote(held), 12)), since, 10))
        }
        for (same in listOf(States.ACCEPTED, States.DECLINED)) {
            assertEquals(emptyList<SendBack>(), compare(Held(quote(same), 11), quote(same)))
        }
        assertEquals("the same answer", emptyList<SendBack>(), compare(Held(quote(States.INVOICED), 11), quote(States.ACCEPTED)))
    }

    private val own = Profile("b", 2, "Hill Ltd", address = "New Street", taxNumber = "GB1", paymentWords = "New account")

    @Test
    fun `business details go back by themselves, except what needs the approval`() {
        val there = own.copy(version = 1, address = "Old Street", paymentWords = "Old account")
        val open = own.copy(paymentWords = "Old account")
        assertEquals(listOf(SendBack.AsChange(open, 1)), compare(Held(own, 11), there))
        val since = mapOf("b" to Held(there, 11))
        assertEquals(listOf(SendBack.AsConflict(open)), Restore.compare(listOf(Held(own, 12)), since, 10))
        assertEquals(emptyList<SendBack>(), compare(Held(own, 9), there))
        assertEquals(emptyList<SendBack>(), compare(Held(own, 11), own.copy(version = 1)))
        val switched = own.copy(aiOn = true)
        assertEquals(listOf(SendBack.AsAiSwitch(switched)), compare(Held(switched, 11), own))
    }

    @Test
    fun `lost payment words, tax number and legal name are found`() {
        fun lost(there: Profile, change: Long = 11) =
            Restore.lostDetails(listOf(Held(own, change)), mapOf("b" to Held(there, 5)), 10)
        for (there in listOf(own.copy(paymentWords = "Old"), own.copy(taxNumber = "GB0"), own.copy(legalName = "Hill"))) {
            assertEquals(own.details, lost(there))
            assertNull("older than the backup", lost(there, change = 10))
        }
        assertNull(lost(own.copy(version = 1, address = "Old")))
    }

    @Test
    fun `drafts come back as drafts`() {
        val draft = Document("d", 2, about = "Tap")
        assertEquals(listOf(SendBack.AsNew(draft)), compare(Held(draft, 11)))
        assertEquals(listOf(SendBack.AsChange(draft, 1)), compare(Held(draft, 11), draft.copy(version = 1, about = "")))
        assertEquals(emptyList<SendBack>(), compare(Held(draft, 11), draft.copy(version = 1)))
    }

    @Test
    fun `a newer list price in a draft is a change too`() {
        val line = Line("l", "Tap", priceFrom = PriceFrom.LIST, price = 9900, itemId = "p")
        val draft = Document("d", 2, lines = listOf(line))
        val older = Document("d", 1, lines = listOf(line.copy(price = 8950)))
        assertEquals(listOf(SendBack.AsChange(draft, 1)), compare(Held(draft, 11), older))
    }

    @Test
    fun `the draft of a credit note is made again from its invoice`() {
        val note = Document("c", 1, Kinds.CREDIT_NOTE, correctsId = "i", reason = "Wrong size")
        assertEquals(listOf(SendBack.AsCredit(note)), compare(Held(note, 11)))
        assertEquals(emptyList<SendBack>(), compare(Held(note, 11), note))
        assertEquals("removed on purpose", emptyList<SendBack>(), compare(Held(note, 9)))
    }

    @Test
    fun `a lost document keeps its mark and the quote it was made from`() {
        val paid = Document("i", 3, Kinds.INVOICE, States.PAID, number = "INV-0001", fromQuoteId = "q")
        assertEquals(listOf(SendBack.AsLostDocument(paid, States.PAID)), compare(Held(paid, 11)))
        assertEquals("q", Restore.lostDocument(paid).fromQuoteId)
        assertEquals("q", Restore.paperOf(Restore.lostDocument(paid)).fromQuoteId)
    }

    @Test
    fun `an invoice goes before the credit note that corrects it`() {
        val note = Document("c", 1, Kinds.CREDIT_NOTE, States.ISSUED, number = "CN-0001", correctsNumber = "INV-0001")
        val invoice = Document("i", 1, Kinds.INVOICE, States.CREDITED, number = "INV-0001")
        val back = Restore.compare(listOf(Held(note, 12), Held(invoice, 11), Held(anna, 13)), emptyMap(), 10)
        assertEquals(listOf("anna", "i", "c"), back.map { it.record.id })
        assertEquals("INV-0001", Restore.lostDocument(note).corrects)
    }

    @Test
    fun `the paper of a lost document shows everything that was handed back`() {
        val lines = listOf(Line("a", "Tap", "each", "2", PriceFrom.TYPED, 8950, taxName = "VAT", taxPercent = "20"))
        val whole = quote.copy(
            about = "New tap", notes = "Ring", customer = CustomerWords("Anna", "Cole Ltd", "9 High Street"),
            business = BusinessWords("Hill Ltd", taxNumber = "GB1"), lines = lines, issuedOn = "2026-12-20",
        ).withPreview()
        val lost = Restore.lostDocument(whole)
        val paper = Restore.paperOf(lost)
        assertEquals(lost, Restore.lostDocument(paper))
        assertEquals(17900L, paper.lines.single().amount)
        assertEquals(listOf(TaxSum("20", 17900, 3580)), paper.taxes)
    }
}
