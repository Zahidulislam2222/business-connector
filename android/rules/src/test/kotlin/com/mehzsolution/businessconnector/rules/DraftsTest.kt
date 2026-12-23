package com.mehzsolution.businessconnector.rules

import java.time.LocalDate
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftsTest {
    private val rate = TaxRate("r", 1, "VAT", "20")
    private val tap = Price("p", 1, "Kitchen tap", "each", 8950, "r")
    private val draft = Document("d", 1, lines = listOf(lineFrom(tap, rate, "l")))

    @Test
    fun `a list price is never sent, and a taken newer price is said`() {
        val line = draftOf(draft, 1, draft).lines.single()
        assertNull(line.price)
        assertFalse(line.takeListPrice)
        val taken = draft.copy(lines = draft.lines.map { it.copy(price = 9500) })
        assertTrue(draftOf(taken, 1, draft).lines.single().takeListPrice)
        val typed = draft.copy(lines = draft.lines.map { it.copy(price = 7, priceFrom = PriceFrom.TYPED) })
        assertEquals(7L, draftOf(typed, 1, draft).lines.single().price)
    }

    @Test
    fun `changes of different things come together`() {
        val opened = draft.copy(lines = draft.lines + Line("m", "Work"), about = "Tap")
        val wanted = opened.copy(lines = listOf(opened.lines[0], opened.lines[1].copy(quantity = "3"), Line("n", "New")), notes = "Mine")
        val now = opened.copy(
            version = 2, about = "Theirs", lines = listOf(opened.lines[0].copy(quantity = "2", amount = 1), opened.lines[1], Line("o", "Other")),
        )
        val merged = checkNotNull(mergeDraft(opened, wanted, now))
        assertEquals(2, merged.version)
        assertEquals("Theirs" to "Mine", merged.about to merged.notes)
        assertEquals(listOf("l" to "2", "m" to "3", "o" to "1", "n" to "1"), merged.lines.map { it.id to it.quantity })
        val without = opened.copy(lines = opened.lines.drop(1))
        assertEquals(listOf("m"), mergeDraft(opened, without, opened.copy(version = 2))?.lines?.map { it.id })
    }

    @Test
    fun `two changes of the same thing never come together`() {
        fun with(quantity: String) = draft.copy(version = 2, lines = draft.lines.map { it.copy(quantity = quantity) })
        assertNull(mergeDraft(draft, with("2"), with("3")))
        assertNull("the quantity belongs to the price", mergeDraft(draft, with("2"), draft.copy(lines = draft.lines.map { it.copy(price = 9) })))
        assertNull("removed there", mergeDraft(draft, with("2"), draft.copy(lines = emptyList())))
        assertNull("removed here", mergeDraft(draft, draft.copy(lines = emptyList()), with("2")))
        assertNull(mergeDraft(draft, draft.copy(notes = "a"), draft.copy(notes = "b")))
        assertNull(mergeDraft(draft, draft.copy(notes = "a"), draft.copy(state = States.ISSUED)))
        assertNull(mergeDraft(draft, draft.copy(notes = "a"), null))
        assertEquals("the same change on both", "2", mergeDraft(draft, with("2"), with("2"))?.lines?.single()?.quantity)
    }

    @Test
    fun `a line that is new to the server goes with the price it had`() {
        val sent = draftOf(draft.withKeptPrices(null), 0, null).lines.single()
        assertEquals(Triple(PriceFrom.TYPED, 8950L, null), Triple(sent.priceFrom, sent.price, sent.itemId))
        assertEquals("the server keeps this one by itself", draft, draft.withKeptPrices(draft))
        val older = draft.copy(lines = draft.lines.map { it.copy(price = 7000) })
        assertEquals(PriceFrom.TYPED, draft.withKeptPrices(older).lines.single().priceFrom)
    }

    @Test
    fun `the preview uses the same rule`() {
        val seen = draft.withPreview()
        assertEquals(10740L, seen.total)
        assertTrue(seen.complete)
        assertEquals(listOf("no_customer"), missingIn(seen))
    }

    @Test
    fun `a late suggestion becomes lines without invented prices`() {
        val heard = Heard(lines = listOf(HeardLine("1", "two taps", true, false, "Kitchen tap", "each", "2", "p", "r"),
            HeardLine("2", "one old pipe", false, true, "Take away old pipe", "", "1")))
        val (known, unknown) = linesFrom(heard, mapOf("p" to tap), mapOf("r" to rate))
        assertEquals(8950L to "20", known.price to known.taxPercent)
        assertEquals(PriceFrom.NONE to null, unknown.priceFrom to unknown.price)
    }

    @Test
    fun `reminders rest after a message and end with the quote`() {
        val profile = Profile("b", 1, remindQuoteDays = 5, remindInvoiceDays = 1)
        val today = LocalDate.parse("2026-12-23")
        val quote = Document("q", state = States.ISSUED, issuedOn = "2026-12-18", dueOn = "2027-01-17")
        val invoice = Document("i", kind = Kinds.INVOICE, state = States.ISSUED, issuedOn = "2026-12-01", dueOn = "2026-12-22")
        fun found(vararg documents: Document, own: Profile = profile) =
            remindersOf(documents.toList(), own, today).map { it.document.id to it.days }
        assertEquals(listOf("i" to 1L, "q" to 5L), found(quote, invoice))
        assertEquals(emptyList<Any>(), found(quote.copy(issuedOn = "2026-12-19"), invoice.copy(dueOn = "2026-12-23")))
        assertEquals(emptyList<Any>(), found(quote.copy(chasedOn = "2026-12-20")))
        assertEquals(listOf("q" to 5L), found(quote.copy(chasedOn = "2026-12-18")))
        assertEquals(emptyList<Any>(), found(quote.copy(dueOn = "2026-12-22"), quote.copy(state = States.ACCEPTED)))
        assertEquals(emptyList<Any>(), found(quote, invoice, own = profile.copy(remindQuoteDays = 0, remindInvoiceDays = 0)))
    }

    @Test
    fun `a recording that stops in the middle of a frame keeps the frames before it`() {
        // 44,100 Hz, mono, AAC-LC, with three frames of 20 bytes of sound; the last one is cut.
        fun frame() = byteArrayOf(-1, -15, 0x50, 0x40, (27 shr 3).toByte(), (27 and 7 shl 5).toByte(), 0) + ByteArray(20)
        val (sound, frames) = Adts.read(frame() + frame() + frame().copyOf(15))!!
        assertEquals(44100 to 1, sound.sampleRate to sound.channels)
        assertEquals(listOf(Adts.Frame(7, 20), Adts.Frame(34, 20)), frames)
        assertArrayEquals(byteArrayOf(0x12, 0x08), sound.config)
        assertEquals(23219L, sound.timeOf(1))
        assertNull(Adts.read(ByteArray(40)))
        assertNull(Adts.read(ByteArray(0)))
    }
}
