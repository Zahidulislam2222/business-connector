package com.mehzsolution.businessconnector.rules

/**
 * A draft as it is sent. `server` is the server's copy: a list line whose price differs from it means that the
 * owner took the newer list price.
 */
fun draftOf(document: Document, version: Int, server: Document?): DocumentIn {
    val before = server?.lines.orEmpty().associateBy { it.id }
    return DocumentIn(
        version = version,
        kind = document.kind,
        customerId = document.customerId,
        about = document.about,
        notes = document.notes,
        days = document.days,
        supplyOn = document.supplyOn,
        captureId = document.captureId,
        fromQuoteId = document.fromQuoteId.takeIf { server == null && document.kind == Kinds.INVOICE },
        lines = document.lines.map { line ->
            val old = before[line.id]
            val fromList = line.priceFrom == PriceFrom.LIST
            LineIn(
                id = line.id,
                name = line.name,
                unit = line.unit,
                quantity = line.quantity,
                priceFrom = line.priceFrom,
                price = if (line.priceFrom == PriceFrom.TYPED) line.price else null,
                itemId = line.itemId,
                taxRateId = line.taxRateId,
                takeListPrice = fromList && old?.priceFrom == PriceFrom.LIST && old.itemId == line.itemId &&
                    old.price != line.price,
            )
        },
    )
}

/** What the owner decides about a line. Sums, names of taxes and hints follow from it. */
private fun Line.choice() = listOf(name, unit, quantity, priceFrom, price, itemId, taxRateId)

/** The same words in both, prices included. */
fun sameDraft(one: Document, other: Document): Boolean {
    fun words(it: Document) = listOf(it.customerId, it.about, it.notes, it.days, it.supplyOn)
    return words(one) == words(other) && one.lines.map { it.id to it.choice() } == other.lines.map { it.id to it.choice() }
}

/**
 * Puts a change that was made on `opened` into what is here `now`. Null when another device changed the same thing
 * meanwhile, or when the draft is gone or issued: then the owner chooses between two versions. One line is one thing,
 * because a quantity belongs to its price.
 */
fun mergeDraft(opened: Document, wanted: Document, now: Document?): Document? {
    if (now == null || now.state != States.DRAFT) return null
    var clear = true
    fun <T> pick(before: T, mine: T, theirs: T): T = when {
        mine == before -> theirs
        theirs == before || theirs == mine -> mine
        else -> mine.also { clear = false }
    }
    val before = opened.lines.associateBy { it.id }
    val mine = wanted.lines.associateBy { it.id }
    val theirs = now.lines.associateBy { it.id }
    val lines = (theirs.keys + mine.keys).mapNotNull { id ->
        val own = mine[id]?.choice()
        if (pick(before[id]?.choice(), own, theirs[id]?.choice()) == own && own != theirs[id]?.choice()) mine[id] else theirs[id]
    }
    val customerId = pick(opened.customerId, wanted.customerId, now.customerId)
    val merged = now.copy(
        customerId = customerId,
        customer = now.customer.takeIf { customerId == now.customerId },
        about = pick(opened.about, wanted.about, now.about),
        notes = pick(opened.notes, wanted.notes, now.notes),
        days = pick(opened.days, wanted.days, now.days),
        supplyOn = pick(opened.supplyOn, wanted.supplyOn, now.supplyOn),
        lines = lines,
    )
    return merged.takeIf { clear }
}

/**
 * For a draft that is new to the server, or whose line is. The server takes today's price for a line from the list,
 * but the owner saw this one, so it goes as a typed price.
 */
fun Document.withKeptPrices(server: Document?): Document {
    val there = server?.lines.orEmpty().associateBy { it.id }
    return copy(
        lines = lines.map { line ->
            val old = there[line.id]
            val stays = old?.priceFrom == PriceFrom.LIST && old.itemId == line.itemId && old.price == line.price
            if (line.priceFrom != PriceFrom.LIST || line.price == null || stays) {
                line
            } else {
                line.copy(priceFrom = PriceFrom.TYPED, itemId = null, newerPrice = null)
            }
        },
    )
}

/** A line from the price list, at the price this phone knows. The server looks the price up again. */
fun lineFrom(item: Price, rate: TaxRate?, id: String) = Line(
    id = id,
    name = item.name,
    unit = item.unit.take(UNIT_MAX),
    priceFrom = PriceFrom.LIST,
    price = item.price,
    itemId = item.id,
    taxRateId = rate?.id,
    taxName = rate?.name.orEmpty(),
    taxPercent = rate?.percent,
)

private const val UNIT_MAX = 20

/** The AI's late result as lines of the owner's own draft. Prices come from the list or are still to be typed. */
fun linesFrom(suggestion: Heard, prices: Map<String, Price>, rates: Map<String, TaxRate>): List<Line> =
    suggestion.lines.map { heard ->
        val item = heard.itemId?.let(prices::get)
        val rate = (heard.taxRateId ?: item?.taxRateId)?.let(rates::get)
        Line(
            id = heard.line,
            name = heard.name.ifBlank { item?.name ?: heard.said },
            unit = heard.unit.ifBlank { item?.unit.orEmpty() },
            quantity = heard.quantity.ifBlank { "1" },
            priceFrom = if (item == null) PriceFrom.NONE else PriceFrom.LIST,
            price = item?.price,
            itemId = item?.id,
            taxRateId = rate?.id,
            taxName = rate?.name.orEmpty(),
            taxPercent = rate?.percent,
        )
    }

/** What this phone can tell about a draft before the server says it: the same codes as `missing`. */
fun missingIn(document: Document): List<String> = buildList {
    if (document.lines.isEmpty()) add("no_lines")
    if (document.lines.any { it.price == null }) add("line_without_price")
    if (document.customerId == null) add("no_customer")
}

fun Profile.forSaving() = ProfileIn(
    legalName, tradingName, address, legalAddress, email, phone, taxLabel, taxNumber, currency, pricesIncludeTax,
    paymentWords, terms, signOff, quoteValidDays, invoiceDueDays, remindQuoteDays, remindInvoiceDays, messages,
    customerSource,
)

/** These say who is paid and who asks for it, so the server wants the owner's approval for a change. */
val Profile.details get() = Details(legalName, taxNumber, paymentWords)

fun Profile.with(details: Details) =
    copy(legalName = details.legalName, taxNumber = details.taxNumber, paymentWords = details.paymentWords)
