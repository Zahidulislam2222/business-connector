package com.mehzsolution.businessconnector.rules

/** A record as this device got it, with the number of its change. ANSWERED: the number did not arrive yet. */
data class Held(val record: Kept, val change: Long) {
    companion object {
        const val ANSWERED = Long.MAX_VALUE
    }
}

/** What this device sends back after the server was restored from a backup. */
sealed interface SendBack {
    val record: Kept

    /** Not there any more: as new. */
    data class AsNew(override val record: Kept) : SendBack

    /** There, but older: as a change on the version that the server has now. */
    data class AsChange(override val record: Kept, val base: Int) : SendBack

    /** There, and changed by another device after the restore. The owner chooses between the two. */
    data class AsConflict(override val record: Kept) : SendBack

    /** `mark`: what the owner had said about it, such as "paid". It is offered when the document is back. */
    data class AsLostDocument(override val record: Document, val mark: String? = null) : SendBack

    /** The draft of a credit note. The server makes it again from its invoice. */
    data class AsCredit(override val record: Document) : SendBack

    /**
     * The backup has no mark or another one. `mark` is "undo" when the owner had taken back the one that the backup
     * still has.
     */
    data class AsLostMark(override val record: Document, val mark: String) : SendBack

    data class AsAiSwitch(override val record: Profile) : SendBack
}

object Restore {
    private val MARKS = setOf(States.ACCEPTED, States.DECLINED, States.PAID)

    /**
     * Compares the old copy with the new one. A record at or below `restoredCounter` that is missing was removed
     * on purpose and stays away.
     */
    fun compare(old: List<Held>, now: Map<String, Held>, restoredCounter: Long): List<SendBack> =
        old.filter { it.change > restoredCounter }.flatMap { held ->
            val record = held.record
            val there = now[record.id]?.record
            val newer = (now[record.id]?.change ?: 0) > restoredCounter
            fun back(version: Int) = if (newer) SendBack.AsConflict(record) else SendBack.AsChange(record, version)
            val item = when (record) {
                is Document -> document(record, there as? Document, newer, ::back)
                is Customer, is Price, is TaxRate -> when {
                    there == null -> SendBack.AsNew(record)
                    unversioned(there) != unversioned(record) -> back(there.version)
                    else -> null
                }
                is Capture -> if (there == null) SendBack.AsNew(record) else null
                is Profile -> (there as? Profile)?.let { profile(record, it, newer) }
                is Message -> null // quickly written again
            }
            val switch = SendBack.AsAiSwitch(record as? Profile ?: return@flatMap listOfNotNull(item))
            listOfNotNull(item, switch.takeIf { !newer && there is Profile && there.aiOn != record.aiOn })
        }.sortedBy(::order)

    /**
     * Payment words, tax number and legal name that only this phone still has. They are never sent back without the
     * owner's approval, but the next invoice would name the old account, so the owner has to hear of it.
     */
    fun lostDetails(old: List<Held>, now: Map<String, Held>, restoredCounter: Long): Details? {
        val held = old.find { it.record is Profile && it.change > restoredCounter }?.record as Profile? ?: return null
        val there = now[held.id]?.record as? Profile ?: return null
        return held.details.takeIf { it != there.details }
    }

    /** Everything that needs no approval. A change that waits here must not carry the lost details either. */
    private fun profile(held: Profile, there: Profile, newer: Boolean): SendBack? {
        val open = held.with(there.details)
        return when {
            held.forSaving() == there.forSaving() -> null
            newer && open.forSaving() != there.forSaving() -> SendBack.AsConflict(open)
            else -> SendBack.AsChange(open, there.version)
        }
    }

    private fun document(held: Document, there: Document?, newer: Boolean, back: (Int) -> SendBack): SendBack? = when {
        held.state == States.DRAFT && held.kind == Kinds.CREDIT_NOTE ->
            SendBack.AsCredit(held).takeIf { there == null && held.correctsId != null }
        held.state == States.DRAFT && there == null -> SendBack.AsNew(held)
        held.state == States.DRAFT && there?.state == States.DRAFT && !sameDraft(held, there) ->
            back(there.version)
        held.state == States.DRAFT -> null
        there == null || there.state == States.DRAFT -> SendBack.AsLostDocument(held, markOf(held))
        else -> lostMark(held, there, newer)?.let { SendBack.AsLostMark(held, it) }
    }

    private fun lostMark(held: Document, there: Document, newer: Boolean): String? = when {
        there.state == States.ISSUED -> markOf(held)
        newer || there.state !in MARKS -> null // a mark from after the restore is somebody's new answer
        held.state == States.ISSUED -> "undo"
        else -> markOf(held).takeIf { it != there.state }
    }

    private fun markOf(held: Document): String? = when (held.state) {
        States.INVOICED -> States.ACCEPTED
        in MARKS -> held.state
        else -> null
    }

    private fun unversioned(record: Kept): Kept = when (record) {
        is Customer -> record.copy(version = 0)
        is Price -> record.copy(version = 0)
        is TaxRate -> record.copy(version = 0)
        else -> record
    }

    /** First what others point to. An invoice before the credit note that corrects it. */
    private fun order(item: SendBack): Int = when (val record = item.record) {
        is TaxRate -> 0
        is Customer -> 1
        is Price -> 2
        is Capture -> 3
        is Document -> when {
            item is SendBack.AsLostDocument && record.kind == Kinds.CREDIT_NOTE -> 6
            item is SendBack.AsLostDocument -> 5
            item is SendBack.AsLostMark -> 7
            item is SendBack.AsCredit -> 8
            else -> 4
        }
        else -> 9
    }

    fun lostDocument(document: Document) = LostDocument(
        id = document.id,
        kind = document.kind,
        number = document.number.orEmpty(),
        issuedOn = document.issuedOn.orEmpty(),
        dueOn = document.dueOn,
        supplyOn = document.supplyOn,
        about = document.about,
        notes = document.notes,
        days = document.days,
        reason = document.reason,
        corrects = document.correctsNumber,
        fromQuoteId = document.fromQuoteId,
        currency = document.currency,
        pricesIncludeTax = document.pricesIncludeTax,
        customer = document.customer ?: CustomerWords(),
        business = document.business,
        lines = document.lines.map {
            LostLine(it.name, it.unit, it.quantity, it.price ?: 0, it.taxName, it.taxPercent)
        },
        sums = listOf(document.net, document.tax, document.total),
    )

    /** The same document as a paper to look at. The sums are the claimed ones; the server checks them again. */
    fun paperOf(lost: LostDocument): Document {
        val lines = lost.lines.mapIndexed { at, line ->
            Line(
                "$at", line.name, line.unit, line.quantity, PriceFrom.TYPED, line.price,
                taxName = line.taxName, taxPercent = line.taxPercent,
            )
        }
        val (net, tax, total) = lost.sums
        return Document(
            lost.id, kind = lost.kind, state = States.ISSUED, number = lost.number, customer = lost.customer,
            business = lost.business, about = lost.about, notes = lost.notes, days = lost.days,
            supplyOn = lost.supplyOn, reason = lost.reason, currency = lost.currency,
            pricesIncludeTax = lost.pricesIncludeTax, lines = lines, issuedOn = lost.issuedOn, dueOn = lost.dueOn,
            correctsNumber = lost.corrects, fromQuoteId = lost.fromQuoteId,
        ).withPreview().copy(net = net, tax = tax, total = total)
    }
}
