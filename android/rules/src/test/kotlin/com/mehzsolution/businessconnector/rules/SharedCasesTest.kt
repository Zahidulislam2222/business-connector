package com.mehzsolution.businessconnector.rules

import java.io.File
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The cases of contract/rules, which the server and the Windows app pass too. */
class SharedCasesTest {
    private inline fun <reified T> cases(name: String): List<T> {
        val file = File(System.getProperty("bc.rules"), name)
        val all = wire.parseToJsonElement(file.readText()).jsonObject.getValue("cases").jsonArray
        assertTrue("$name has no cases", all.isNotEmpty())
        return all.map { wire.decodeFromJsonElement<T>(it) }
    }

    @Serializable
    private data class SumLine(val quantity: String, val price: Long?, val taxPercent: String?)

    @Serializable
    private data class Sums(
        val amounts: List<Long?>,
        val nets: List<Long?>,
        val taxes: List<TaxSum>,
        val net: Long,
        val tax: Long,
        val total: Long,
        val complete: Boolean,
    )

    @Serializable
    private data class SumCase(
        val name: String,
        val pricesIncludeTax: Boolean,
        val lines: List<SumLine>,
        val result: Sums,
    )

    @Test
    fun `sums and tax`() {
        for (case in cases<SumCase>("totals.json")) {
            val lines = case.lines.map {
                Line(id = "", quantity = it.quantity, price = it.price, taxPercent = it.taxPercent)
            }
            val got = workOut(lines, case.pricesIncludeTax)
            val sums = Sums(got.amounts, got.nets, got.taxes, got.net, got.tax, got.total, got.complete)
            assertEquals(case.name, case.result, sums)
        }
    }

    @Serializable
    private data class MoneyCase(val amount: Long, val currency: String, val written: String)

    @Test
    fun `written amounts`() {
        for (case in cases<MoneyCase>("money.json")) {
            assertEquals(case.written, Money.written(case.amount, case.currency))
            assertEquals(case.amount, Money.read(case.written, case.currency))
        }
    }

    @Serializable
    private data class TypedCase(
        val field: String,
        val typed: String,
        val currency: String = "",
        val read: JsonPrimitive,
    )

    @Test
    fun `typed numbers are read or refused, never guessed`() {
        for (case in cases<TypedCase>("typed.json")) {
            val got = when (case.field) {
                "money" -> Money.read(case.typed, case.currency)?.toString()
                "quantity" -> Numbers.quantity(case.typed)
                "percent" -> Numbers.percent(case.typed)
                else -> error("a kind of field that this app does not know: ${case.field}")
            }
            assertEquals("${case.field} \"${case.typed}\"", case.read.contentOrNull, got)
        }
    }

    @Serializable
    private data class StateCase(val kind: String, val state: String, val can: Set<String>)

    @Test
    fun `what can be done with a document`() {
        val known = cases<StateCase>("states.json")
        for (case in known) {
            assertEquals(case.toString(), case.can, whatCan(case.kind, case.state).map { it.name.lowercase() }.toSet())
        }
        assertEquals(emptySet<Can>(), whatCan(Kinds.QUOTE, "something new"))
    }

    @Serializable
    private data class ToneCase(val kind: String, val state: String, val expired: Boolean, val tone: String)

    @Test
    fun `the color of a state`() {
        val names = mapOf(Tone.GOOD to "good", Tone.WAIT to "waiting", Tone.PLAIN to "plain", Tone.BAD to "bad")
        for (case in cases<ToneCase>("tones.json")) {
            val document = Document(id = "", kind = case.kind, state = case.state, expired = case.expired)
            assertEquals(case.toString(), case.tone, names[document.tone])
        }
    }

    @Serializable
    private data class ApprovalCase(
        val command: String,
        val target: String,
        val fingerprint: String,
        val commandId: String,
        val text: String,
    )

    @Test
    fun `text that the approval key signs`() {
        for (case in cases<ApprovalCase>("approval.json")) {
            assertEquals(case.text, approvalText(case.command, case.target, case.fingerprint, case.commandId))
        }
    }

    @Test
    fun `every kind of answer of the contract can be read`() {
        val contract = wire.parseToJsonElement(File(System.getProperty("bc.rules"), "../openapi.json").readText())
        val shapes = contract.jsonObject.getValue("components").jsonObject.getValue("schemas").jsonObject
        fun fields(name: String): Set<String> =
            shapes.getValue(name).jsonObject.getValue("properties").jsonObject.keys

        fun written(value: String) = (wire.parseToJsonElement(value) as JsonObject).keys
        val ours = mapOf(
            "DocumentOut" to wire.encodeToString(Document(id = "a")),
            "LineOut" to wire.encodeToString(Line(id = "a")),
            "CaptureOut" to wire.encodeToString(Capture(id = "a")),
            "CustomerOut" to wire.encodeToString(Customer(id = "a")),
            "PriceOut" to wire.encodeToString(Price(id = "a")),
            "TaxRateOut" to wire.encodeToString(TaxRate(id = "a")),
            "MessageOut" to wire.encodeToString(Message(id = "a")),
            "ProfileOut" to wire.encodeToString(Profile(id = "a", version = 1)),
            "HeardLine" to wire.encodeToString(HeardLine(line = "a")),
            "LostDocument" to wire.encodeToString(Restore.lostDocument(Document(id = "a"))),
            "DocumentIn" to wire.encodeToString(draftOf(Document(id = "a"), 0, null)),
            "LineIn" to wire.encodeToString(draftOf(Document("a", lines = listOf(Line("l"))), 0, null).lines[0]),
            "ProfileIn" to wire.encodeToString(Profile("a", 1).forSaving()),
        )
        for ((name, value) in ours) assertEquals(name, fields(name), written(value))
    }
}
