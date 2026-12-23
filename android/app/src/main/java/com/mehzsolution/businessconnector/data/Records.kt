package com.mehzsolution.businessconnector.data

import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.rules.CustomerIn
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.rules.Message
import com.mehzsolution.businessconnector.rules.Price
import com.mehzsolution.businessconnector.rules.PriceIn
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.ProfileSave
import com.mehzsolution.businessconnector.rules.TaxRate
import com.mehzsolution.businessconnector.rules.TaxRateIn
import com.mehzsolution.businessconnector.rules.draftOf
import com.mehzsolution.businessconnector.rules.forSaving
import com.mehzsolution.businessconnector.rules.wire
import kotlin.reflect.KClass

/** The kinds of records of which this phone keeps a copy, as the server names them. */
enum class Kind(val word: String, val path: String, val type: KClass<out Kept>) {
    PROFILE("profile", "profile", Profile::class),
    CUSTOMER("customer", "customers", Customer::class),
    TAX_RATE("tax_rate", "tax-rates", TaxRate::class),
    PRICE("price", "prices", Price::class),
    DOCUMENT("document", "documents", Document::class),
    CAPTURE("capture", "captures", Capture::class),
    MESSAGE("message", "messages", Message::class),
    ;

    fun read(text: String): Kept = when (this) {
        PROFILE -> wire.decodeFromString<Profile>(text)
        CUSTOMER -> wire.decodeFromString<Customer>(text)
        TAX_RATE -> wire.decodeFromString<TaxRate>(text)
        PRICE -> wire.decodeFromString<Price>(text)
        DOCUMENT -> wire.decodeFromString<Document>(text)
        CAPTURE -> wire.decodeFromString<Capture>(text)
        MESSAGE -> wire.decodeFromString<Message>(text)
    }

    fun key(id: String) = "$word:$id"

    fun address(id: String) = if (this == PROFILE) "/profile" else "/$path/$id"

    companion object {
        fun of(word: String): Kind? = entries.find { it.word == word }

        fun of(record: Kept): Kind = when (record) {
            is Profile -> PROFILE
            is Customer -> CUSTOMER
            is TaxRate -> TAX_RATE
            is Price -> PRICE
            is Document -> DOCUMENT
            is Capture -> CAPTURE
            is Message -> MESSAGE
        }
    }
}

fun Kept.text(): String = when (this) {
    is Profile -> wire.encodeToString(this)
    is Customer -> wire.encodeToString(this)
    is TaxRate -> wire.encodeToString(this)
    is Price -> wire.encodeToString(this)
    is Document -> wire.encodeToString(this)
    is Capture -> wire.encodeToString(this)
    is Message -> wire.encodeToString(this)
}

/** What a save sends. The version is put in when it is really sent. */
fun Kept.forSaving(server: Kept?): String = when (this) {
    is Profile -> wire.encodeToString(ProfileSave(0, forSaving()))
    is Customer -> wire.encodeToString(CustomerIn(0, name, company, email, phone, address, notes))
    is TaxRate -> wire.encodeToString(TaxRateIn(0, name, percent))
    is Price -> wire.encodeToString(PriceIn(0, name, unit, price, taxRateId, alsoCalled))
    is Document -> wire.encodeToString(draftOf(this, 0, server as? Document))
    is Capture, is Message -> error("a note is sent once and a message never")
}

/** What must be on the server before this can be. */
fun Kept.needs(): Set<String> = when (this) {
    is Price -> setOfNotNull(taxRateId?.let(Kind.TAX_RATE::key))
    is Document -> buildSet {
        customerId?.let { add(Kind.CUSTOMER.key(it)) }
        for (line in lines) {
            line.itemId?.let { add(Kind.PRICE.key(it)) }
            line.taxRateId?.let { add(Kind.TAX_RATE.key(it)) }
        }
    }
    else -> emptySet()
}

/** A record as a screen shows it: the owner's own version while it waits, otherwise the server's. */
data class Seen<out T : Kept>(
    val value: T,
    val waiting: Boolean,
    val server: T?,
    /** Where it stands among the changes; what waits here is the newest. */
    val change: Long = Long.MAX_VALUE,
)

/** Names of the single values. */
object Values {
    const val COPY = "copy"
    const val CURSOR = "cursor"
    const val GENERATION = "generation"
    const val BUSINESS = "business"
    const val ME = "me"
    const val CONFIG = "config"
    const val DEVICES = "devices"
    const val REQUESTS = "requests"
    const val ACTIVITY = "activity"
    const val RESTORE = "restore"
    const val SYNCED_AT = "synced_at"
    /** What is here is of an unknown business. */
    const val NO_OWNER = "no_owner"

    /** Payment words, tax number and legal name that a restore of the server lost, until the owner decides. */
    const val LOST_DETAILS = "lost_details"

    /** What the owner had said about documents that the server lost, until they are back there. */
    const val LOST_MARKS = "lost_marks"
    const val REMINDERS_ASKED = "reminders_asked"

    fun message(id: String) = "message:$id"

    fun suggestion(id: String) = "suggestion:$id"

    fun saidWrong(id: String) = "wrong:$id"
}
