package com.mehzsolution.businessconnector.rules

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNamingStrategy

/**
 * What goes over the wire, as contract/openapi.json says. Fields this app does not know are ignored, because an
 * installed app may be older than the server.
 */
val wire = Json {
    ignoreUnknownKeys = true
    encodeDefaults = true
    namingStrategy = JsonNamingStrategy.SnakeCase
}

@Serializable
data class Problem(
    val error: String = "",
    val message: String = "",
    val serverTime: Long? = null,
    val fingerprint: String? = null,
    val fields: List<ProblemField> = emptyList(),
    val missing: List<String> = emptyList(),
    val page: String? = null,
    val current: Change? = null,
    val reason: String? = null,
)

/** `fields` is a list of names for approval_needed and a list of places for check_fields. */
@Serializable(with = ProblemFieldReader::class)
data class ProblemField(val field: String)

@Serializable
data class Tokens(val accessToken: String, val refreshToken: String, val expiresIn: Long, val deviceId: String)

@Serializable
data class Device(
    val id: String,
    val name: String,
    val platform: String,
    val createdAt: String,
    val lastUsed: String? = null,
    val thisOne: Boolean = false,
    val canApprove: Boolean = false,
)

@Serializable
data class Me(
    val email: String,
    val business: String,
    val timezone: String,
    val device: Device,
    val codesLeft: Int,
    val hasSecondContact: Boolean,
    val accountPage: String,
    val supportEmail: String,
)

@Serializable
data class Devices(val devices: List<Device>)

@Serializable
data class AiState(
    val ready: Boolean,
    val whyNot: String,
    val speechCompany: String,
    val writingCompany: String,
    val callsToday: Int = 0,
    val callsADay: Int = 0,
)

@Serializable
data class Config(
    val serverTime: String,
    val voiceMaxBytes: Long,
    val voiceMaxSeconds: Int,
    val photoMaxBytes: Long,
    val photosPerNote: Int,
    val linesMax: Int,
    val currencies: List<String>,
    val uploadsOpen: Boolean,
    val ai: AiState,
    val privacyPage: String,
    val helpPage: String,
    val removalPage: String,
)

/** A record of which every device keeps a copy. */
sealed interface Kept {
    val id: String
    val version: Int
}

@Serializable
data class Profile(
    override val id: String,
    override val version: Int,
    val legalName: String = "",
    val tradingName: String = "",
    val address: String = "",
    val legalAddress: String = "",
    val email: String = "",
    val phone: String = "",
    val taxLabel: String = "",
    val taxNumber: String = "",
    val currency: String = "GBP",
    val pricesIncludeTax: Boolean = false,
    val paymentWords: String = "",
    val terms: String = "",
    val signOff: String = "",
    val quoteValidDays: Int = 30,
    val invoiceDueDays: Int = 14,
    val remindQuoteDays: Int = 0,
    val remindInvoiceDays: Int = 0,
    val messages: Map<String, String> = emptyMap(),
    val customerSource: String = "own",
    val aiOn: Boolean = false,
    val aiAgreed: Boolean = false,
    val detailsChanged: Boolean = false,
) : Kept

/** What only the owner's approval can change. */
@Serializable
data class Details(val legalName: String, val taxNumber: String, val paymentWords: String)

@Serializable
data class ProfileIn(
    val legalName: String,
    val tradingName: String,
    val address: String,
    val legalAddress: String,
    val email: String,
    val phone: String,
    val taxLabel: String,
    val taxNumber: String,
    val currency: String,
    val pricesIncludeTax: Boolean,
    val paymentWords: String,
    val terms: String,
    val signOff: String,
    val quoteValidDays: Int,
    val invoiceDueDays: Int,
    val remindQuoteDays: Int,
    val remindInvoiceDays: Int,
    val messages: Map<String, String>,
    val customerSource: String,
)

@Serializable
data class Approval(val fingerprint: String, val key: String, val signature: String)

@Serializable
data class ProfileSave(val version: Int, val profile: ProfileIn, val approval: Approval? = null)

@Serializable
data class Customer(
    override val id: String,
    override val version: Int = 0,
    val name: String = "",
    val company: String = "",
    val email: String = "",
    val phone: String = "",
    val address: String = "",
    val notes: String = "",
) : Kept

@Serializable
data class CustomerIn(
    val version: Int,
    val name: String,
    val company: String,
    val email: String,
    val phone: String,
    val address: String,
    val notes: String,
)

@Serializable
data class TaxRate(
    override val id: String,
    override val version: Int = 0,
    val name: String = "",
    val percent: String = "0",
) : Kept

@Serializable
data class TaxRateIn(val version: Int, val name: String, val percent: String)

@Serializable
data class Price(
    override val id: String,
    override val version: Int = 0,
    val name: String = "",
    val unit: String = "each",
    val price: Long = 0,
    val taxRateId: String? = null,
    val alsoCalled: String = "",
) : Kept

@Serializable
data class PriceIn(
    val version: Int,
    val name: String,
    val unit: String,
    val price: Long,
    val taxRateId: String?,
    val alsoCalled: String,
)

@Serializable
data class Capture(
    override val id: String,
    override val version: Int = 0,
    val state: String = CaptureState.HERE,
    val text: String = "",
    val recordedAt: String = "",
    val voiceId: String? = null,
    val photoIds: List<String> = emptyList(),
    val missingFiles: List<String> = emptyList(),
    val customerId: String? = null,
    val heard: String = "",
    val problem: String = "",
    val documentId: String? = null,
) : Kept

object CaptureState {
    const val HERE = "here" // only on this phone so far; the server never says this
    const val UPLOADING = "uploading"
    const val WORKING = "working"
    const val DRAFTED = "drafted"
    const val KEPT = "kept"
    const val PAUSED = "paused"
    const val FAILED = "failed"
}

@Serializable
data class CaptureIn(
    val text: String,
    val recordedAt: String,
    val voiceId: String?,
    val photoIds: List<String>,
    val customerId: String?,
    val wantsDraft: Boolean,
)

@Serializable
data class Line(
    val id: String,
    val name: String = "",
    val unit: String = "",
    val quantity: String = "1",
    val priceFrom: String = PriceFrom.NONE,
    val price: Long? = null,
    val itemId: String? = null,
    val taxRateId: String? = null,
    val taxName: String = "",
    val taxPercent: String? = null,
    val amount: Long? = null,
    val net: Long? = null,
    val newerPrice: Long? = null,
)

object PriceFrom {
    const val LIST = "list"
    const val TYPED = "typed"
    const val NONE = "none"
}

@Serializable
data class LineIn(
    val id: String,
    val name: String,
    val unit: String,
    val quantity: String,
    val priceFrom: String,
    val price: Long?,
    val itemId: String?,
    val taxRateId: String?,
    val takeListPrice: Boolean,
)

@Serializable
data class DocumentIn(
    val version: Int,
    val kind: String,
    val customerId: String?,
    val about: String,
    val notes: String,
    val days: Int,
    val supplyOn: String?,
    val lines: List<LineIn>,
    val captureId: String?,
    /** For an invoice draft that a restore lost, so that its quote is not invoiced twice. */
    val fromQuoteId: String?,
)

@Serializable
data class TaxSum(val percent: String, val net: Long, val tax: Long)

@Serializable
data class HeardLine(
    val line: String,
    val said: String = "",
    val matched: Boolean = false,
    val unsure: Boolean = false,
    val name: String = "",
    val unit: String = "",
    val quantity: String = "",
    val itemId: String? = null,
    val taxRateId: String? = null,
)

@Serializable
data class Heard(
    val text: String = "",
    val customer: String = "",
    val about: String = "",
    val lines: List<HeardLine> = emptyList(),
    val doubts: List<String> = emptyList(),
)

@Serializable
data class CustomerWords(
    val name: String = "",
    val company: String = "",
    val address: String = "",
    val email: String = "",
    val phone: String = "",
)

@Serializable
data class BusinessWords(
    val legalName: String = "",
    val tradingName: String = "",
    val address: String = "",
    val legalAddress: String = "",
    val email: String = "",
    val phone: String = "",
    val taxLabel: String = "",
    val taxNumber: String = "",
    val paymentWords: String = "",
    val terms: String = "",
)

@Serializable
data class Document(
    override val id: String,
    override val version: Int = 0,
    val kind: String = Kinds.QUOTE,
    val state: String = States.DRAFT,
    val expired: Boolean = false,
    val madeBy: String = "owner",
    val number: String? = null,
    val customerId: String? = null,
    val customer: CustomerWords? = null,
    val business: BusinessWords = BusinessWords(),
    val about: String = "",
    val notes: String = "",
    val days: Int = 30,
    val supplyOn: String? = null,
    val reason: String = "",
    val currency: String = "GBP",
    val pricesIncludeTax: Boolean = false,
    val lines: List<Line> = emptyList(),
    val taxes: List<TaxSum> = emptyList(),
    val net: Long = 0,
    val tax: Long = 0,
    val total: Long = 0,
    val complete: Boolean = true,
    val issuedOn: String? = null,
    val dueOn: String? = null,
    val fromQuoteId: String? = null,
    val correctsId: String? = null,
    val correctsNumber: String? = null,
    val captureId: String? = null,
    val heard: Heard? = null,
    val suggestion: Heard? = null,
    val fingerprint: String = "",
    val missing: List<String> = emptyList(),
    val cannotPrint: List<String> = emptyList(),
    val detailsChanged: Boolean = false,
    val pdfId: String? = null,
    val chasedOn: String? = null,
    val recovered: Boolean = false,
) : Kept

@Serializable
data class IssueIn(val approval: Approval, val detailsConfirmed: Boolean)

@Serializable
data class Decision(val approval: Approval)

@Serializable
data class Refusal(val fingerprint: String)

@Serializable
data class NewId(val id: String)

@Serializable
data class CreditIn(val id: String, val reason: String)

@Serializable
data class MarkIn(val key: String, val mark: String)

@Serializable
data class MessageIn(val id: String, val purpose: String, val byAi: Boolean, val tone: String)

@Serializable
data class Switch(val on: Boolean)

@Serializable
data class Choice(val apply: Boolean, val approval: Approval? = null)

@Serializable
data class Message(
    override val id: String,
    override val version: Int = 0,
    val documentId: String = "",
    val purpose: String = "",
    val state: String = "writing",
    val text: String = "",
    val madeBy: String = "template",
) : Kept

@Serializable
data class Change(
    val change: Long = 0,
    val kind: String,
    val id: String,
    val removed: Boolean = false,
    val profile: Profile? = null,
    val customer: Customer? = null,
    val taxRate: TaxRate? = null,
    val price: Price? = null,
    val document: Document? = null,
    val capture: Capture? = null,
    val message: Message? = null,
) {
    fun record(): Kept? = profile ?: customer ?: taxRate ?: price ?: document ?: capture ?: message
}

@Serializable
data class Changes(
    val generation: Int,
    val reload: Boolean,
    val cursor: Long,
    val more: Boolean,
    val changes: List<Change>,
    val restoredCounter: Long? = null,
)

@Serializable
data class ClaudeRequest(
    val id: String,
    val what: String,
    val details: List<List<String>> = emptyList(),
    val state: String,
    val waiting: Boolean,
    val message: String = "",
    val expiresAt: String,
    val fingerprint: String,
)

@Serializable
data class ClaudeRequests(val requests: List<ClaudeRequest> = emptyList())

@Serializable
data class ActivityLine(val id: Long, val at: String, val who: String, val what: String, val outcome: String)

@Serializable
data class ActivityPage(val lines: List<ActivityLine> = emptyList(), val older: Long? = null)

@Serializable
data class NumberState(
    val kind: String,
    val prefix: String,
    val next: Int,
    val confirmed: Boolean,
    val missing: List<String> = emptyList(),
)

@Serializable
data class RestoreCheck(
    val id: String,
    val kind: String,
    val documentId: String? = null,
    val number: String,
    /** What a device holds: accepted, declined, paid or undo. Null for a document. */
    val mark: String? = null,
    /** For people who read the answer. The app has its own words, see `mark`. */
    val says: String,
    /** What the owner signs to take a document back; empty for a mark. */
    val fingerprint: String = "",
    val document: LostDocument? = null,
    val cannotPrint: List<String> = emptyList(),
)

@Serializable
data class RestoreState(
    val restoredCounter: Long? = null,
    val checksOpen: Boolean = false,
    val numbers: List<NumberState> = emptyList(),
    val checks: List<RestoreCheck> = emptyList(),
) {
    val needsOwner get() = checksOpen || numbers.any { restoredCounter != null && !it.confirmed }
}

@Serializable
data class LastNumbers(val quote: Int, val invoice: Int, val creditNote: Int)

@Serializable
data class LostMark(val documentId: String, val mark: String)

@Serializable
data class LostLine(
    val name: String,
    val unit: String,
    val quantity: String,
    val price: Long,
    val taxName: String,
    val taxPercent: String?,
)

@Serializable
data class LostDocument(
    val id: String,
    val kind: String,
    val number: String,
    val issuedOn: String,
    val dueOn: String?,
    val supplyOn: String?,
    val about: String,
    val notes: String,
    val days: Int,
    val reason: String,
    val corrects: String?,
    /** So that the quote is not invoiced twice. */
    val fromQuoteId: String? = null,
    val currency: String,
    val pricesIncludeTax: Boolean,
    val customer: CustomerWords,
    val business: BusinessWords,
    val lines: List<LostLine>,
    val sums: List<Long>,
)
