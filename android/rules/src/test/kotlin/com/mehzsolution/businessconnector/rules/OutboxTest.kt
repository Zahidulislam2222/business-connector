package com.mehzsolution.businessconnector.rules

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OutboxTest {
    private data class E(
        override val record: String,
        override val op: String = Op.SAVE,
        override val creates: Boolean = false,
        override val needs: Set<String> = emptySet(),
        override val after: Set<String> = emptySet(),
        override val parked: Boolean = false,
        override val maybeArrived: Boolean = false,
        override val notBefore: Long = 0,
        override val code: String = "",
    ) : Waiting

    @Test
    fun `in order, and a parked entry holds back only its own record`() {
        val parked = E("customer:1", parked = true)
        val second = E("customer:1")
        val other = E("customer:2")
        assertEquals(other, Outbox.next(listOf(parked, second, other), 0))
        assertEquals(second, Outbox.next(listOf(second, other), 0))
        assertNull(Outbox.next(listOf(parked, second), 0))
    }

    @Test
    fun `a paused entry lets others go and comes back`() {
        val paused = E("price:1", notBefore = 100)
        val other = E("price:2")
        assertEquals(other, Outbox.next(listOf(paused, other), 50))
        assertEquals(paused, Outbox.next(listOf(paused, other), 100))
        assertEquals(100L, Outbox.nextTime(listOf(paused, E("price:3", parked = true))))
        assertNull(Outbox.nextTime(listOf(E("price:3", parked = true))))
    }

    @Test
    fun `files and new customers go before what names them, also when they were added later`() {
        val note = E("capture:1", creates = true, needs = setOf("file:1", "customer:9"))
        val file = E("file:1", Op.FILE, creates = true)
        assertEquals(file, Outbox.next(listOf(note, file), 0))
        assertEquals(note, Outbox.next(listOf(note), 0))
        // A change of a customer that the server already has holds nobody back.
        assertEquals(note, Outbox.next(listOf(note, E("customer:9", parked = true)), 0))
        assertNull(Outbox.next(listOf(note, file.copy(parked = true)), 0))
    }

    @Test
    fun `an invoice waits for the mark on its quote`() {
        val mark = E("document:q", Op.MARK)
        val invoice = E("document:i", Op.OTHER, creates = true, after = setOf("document:q"))
        assertEquals(mark, Outbox.next(listOf(mark, invoice), 0))
        assertNull(Outbox.next(listOf(mark.copy(parked = true), invoice), 0))
        assertEquals(invoice, Outbox.next(listOf(invoice, mark), 0))
    }

    @Test
    fun `each answer is saved, later or for the owner`() {
        fun at(status: Int?, code: String = "", op: String = Op.SAVE) = Outbox.outcome(status, code, op)
        assertEquals(Outcome.Saved, at(200))
        assertEquals(Outcome.Later(everything = true, maybeArrived = true), at(null))
        assertEquals(Outcome.Later(everything = true, maybeArrived = false), at(429, "too_many_requests"))
        assertEquals(Outcome.Later(everything = false, maybeArrived = false), at(503, "uploads_paused"))
        assertEquals(Outcome.Later(everything = false, maybeArrived = true), at(500, "our_side"))
        assertEquals(Outcome.Later(everything = false, maybeArrived = true), at(503, "too_slow", Op.FILE))
        assertEquals(Outcome.NeedsOwner("changed_elsewhere"), at(409, "changed_elsewhere"))
        assertEquals(Outcome.NeedsOwner("removed_elsewhere"), at(410, "removed_elsewhere"))
        assertEquals(Outcome.NeedsOwner("check_fields"), at(422, "check_fields"))
        assertEquals(Outcome.NeedsOwner("http_418"), at(418))
        assertEquals(Outcome.Saved, at(404, "not_found", Op.REMOVE))
        assertEquals(Outcome.NeedsOwner("in_use"), at(409, "in_use", Op.REMOVE))
    }

    @Test
    fun `pauses grow and stop growing`() {
        assertEquals(listOf(5_000L, 10_000L, 20_000L), (0..2).map(Outbox::pause))
        assertEquals(900_000L, Outbox.pause(50))
    }

    @Test
    fun `a newer edit replaces a waiting one, but never one that may have arrived`() {
        val waiting = E("customer:1", creates = true)
        assertEquals(Outbox.Place.Into(waiting, again = false), Outbox.placeFor(listOf(waiting)))
        assertEquals(Outbox.Place.AtTheEnd, Outbox.placeFor(listOf(waiting.copy(maybeArrived = true))))
        assertEquals(Outbox.Place.AtTheEnd, Outbox.placeFor(emptyList<E>()))
        assertEquals(Outbox.Place.AtTheEnd, Outbox.placeFor(listOf(E("document:1", Op.MARK))))
    }

    @Test
    fun `new content gives a refused entry a new chance, but not one with two versions`() {
        val refused = E("price:1", parked = true, code = "check_fields")
        assertEquals(Outbox.Place.Into(refused, again = true), Outbox.placeFor(listOf(refused)))
        val conflict = refused.copy(code = "changed_elsewhere")
        assertEquals(Outbox.Place.Into(conflict, again = false), Outbox.placeFor(listOf(conflict)))
    }

    @Test
    fun `what waits behind a parked or paused entry does not ask for another look`() {
        val parked = E("customer:1", creates = true, parked = true)
        val draft = E("document:1", needs = setOf("customer:1"))
        assertNull(Outbox.nextTime(listOf(parked, draft)))
        assertEquals(70L, Outbox.nextTime(listOf(parked.copy(parked = false, notBefore = 70), draft)))
        assertEquals(0L, Outbox.nextTime(listOf(parked, draft, E("customer:2"))))
        assertNull(Outbox.nextTime(emptyList()))
        val one = E("customer:3", creates = true, needs = setOf("customer:4"))
        assertNull("no end without a circle check", Outbox.nextTime(listOf(one, E("customer:4", creates = true, needs = setOf("customer:3")))))
    }

    @Test
    fun `the newest edit takes the place of a refused one`() {
        val refused = E("document:1", parked = true)
        val newer = E("document:1", code = "newer")
        assertEquals(newer, Outbox.newerThan(refused, listOf(E("document:1"), newer)))
        assertNull(Outbox.newerThan(refused, emptyList()))
        assertNull(Outbox.newerThan(refused, listOf(newer, E("document:1", Op.MARK))))
        assertNull(Outbox.newerThan(refused.copy(op = Op.OTHER), listOf(newer)))
    }

    @Test
    fun `removing what never left the phone sends nothing`() {
        val create = E("customer:1", creates = true)
        assertFalse(Outbox.removal(listOf(create)).send)
        assertTrue(Outbox.removal(listOf(create.copy(maybeArrived = true))).send)
        assertTrue(Outbox.removal(emptyList<E>()).send)
        assertTrue("the first answer may be lost", Outbox.removal(listOf(create.copy(parked = true))).send)
        assertEquals(listOf(E("customer:1")), Outbox.removal(listOf(E("customer:1"))).drop)
    }
}
