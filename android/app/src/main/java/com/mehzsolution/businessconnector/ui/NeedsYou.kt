package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Entry
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.data.forSaving
import com.mehzsolution.businessconnector.rules.Approval
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.Change
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.rules.Details
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.LastNumbers
import com.mehzsolution.businessconnector.rules.Line
import com.mehzsolution.businessconnector.rules.LostDocument
import com.mehzsolution.businessconnector.rules.Message
import com.mehzsolution.businessconnector.rules.Money
import com.mehzsolution.businessconnector.rules.Op
import com.mehzsolution.businessconnector.rules.Price
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.Restore
import com.mehzsolution.businessconnector.rules.RestoreCheck
import com.mehzsolution.businessconnector.rules.RestoreState
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.rules.TaxRate
import com.mehzsolution.businessconnector.rules.wire
import com.mehzsolution.businessconnector.rules.with
import com.mehzsolution.businessconnector.ui.theme.Space
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject

@Composable
fun NeedsYouScreen(go: Go) {
    val store = LocalServices.current.store
    val waiting by remember { store.waiting() }.collectAsStateWithLifecycle(null)
    val restore by remember { store.watchAs<RestoreState>(Values.RESTORE) }.collectAsStateWithLifecycle(null)
    val lost by remember { store.lostDetails() }.collectAsStateWithLifecycle(null)
    val parked = waiting.orEmpty().filter { it.parked }
    val after = restore?.takeIf { it.needsOwner }
    Page(title = stringResource(R.string.needs_you), back = go::back, pull = true) {
        if (after != null) item { AfterRestore(after) }
        lost?.let { details ->
            item { LostDetails(details, ready = waiting.orEmpty().none { it.record.startsWith(Kind.PROFILE.word) }) }
        }
        if (parked.isEmpty() && after == null && lost == null) item { Soft(stringResource(R.string.needs_you_empty)) }
        items(parked.size, { parked[it].seq }) { ParkedCard(parked[it], go) }
    }
}

/** Payment words, tax number or legal name went back to older ones with the backup. Nothing is issued until this is decided. */
@Composable
private fun LostDetails(lost: Details, ready: Boolean) {
    val services = LocalServices.current
    val store = services.store
    val seen by remember { store.profile() }.collectAsStateWithLifecycle(null)
    val theirs = seen?.server ?: return
    val doing = rememberDoing("lost details")
    var dropping by remember { mutableStateOf(false) }
    val send = detailsSender(doing, {
        val now = checkNotNull(store.profile().first()?.server)
        now.with(lost) to now.version
    }) { store.forget(Values.LOST_DETAILS) }
    Notice(stringResource(R.string.lost_details), Tone.BAD) {
        Text(stringResource(R.string.lost_details_text))
        doing.trouble?.let { trouble ->
            Text(if (trouble.code == "no_signal") stringResource(R.string.details_no_signal) else troubleWords(trouble))
        }
        Versions(theirs.with(lost), theirs)
        if (!ready) Text(stringResource(R.string.lost_details_wait))
        Buttons {
            SideButton(stringResource(R.string.lost_details_mine), send, enabled = ready && !doing.busy)
            SideButton(stringResource(R.string.take_theirs), { dropping = true }, enabled = !doing.busy)
        }
    }
    if (dropping) {
        Question(
            stringResource(R.string.take_theirs), stringResource(R.string.lost_details_drop),
            stringResource(R.string.take_theirs),
            onYes = {
                dropping = false
                services.scope.launch { store.forget(Values.LOST_DETAILS) }
            },
            onNo = { dropping = false }, bad = true,
        )
    }
}

@Composable
private fun ParkedCard(entry: Entry, go: Go) {
    val services = LocalServices.current
    val store = services.store
    var discarding by remember { mutableStateOf(false) }
    val kind = Kind.of(entry.record.substringBefore(":"))
    val id = entry.record.substringAfter(":")
    val mine by produceState<Kept?>(null, entry) { value = kind?.let { store.find<Kept>(it, id) } }
    val theirs = remember(entry.theirs) { entry.theirs?.let { wire.decodeFromString<Change>(it).record() } }
    val own = entry.op == Op.SAVE && kind != Kind.PROFILE
    fun decide(what: suspend () -> Unit) {
        services.scope.launch { what() }
    }
    Notice(nameOf(entry, mine), Tone.BAD) {
        Text(troubleWords(entry.code, entry.words))
        if (theirs != null && mine != null) Versions(checkNotNull(mine), theirs)
        Buttons {
            when {
                entry.code == "changed_elsewhere" && entry.op == Op.SAVE -> {
                    SideButton(stringResource(R.string.keep_mine), { decide { store.keepMine(entry.seq) } })
                    SideButton(stringResource(R.string.take_theirs), { decide { store.discard(entry.seq) } })
                }
                own && entry.code in setOf("removed_elsewhere", "already_issued", "not_found") -> {
                    SideButton(stringResource(R.string.keep_mine_as_new), { decide { store.keepMine(entry.seq) } })
                    WordButton(stringResource(R.string.discard_change), { discarding = true }, bad = true)
                }
                else -> {
                    if (entry.op == Op.SAVE) {
                        SideButton(stringResource(R.string.open), {
                            when (val record = mine) {
                                is Document -> go.document(record)
                                is Customer -> go.to(At.Customer(id))
                                is Price -> go.to(At.Price(id))
                                is TaxRate -> go.to(At.TaxRates)
                                is Profile -> go.to(At.Business)
                                else -> Unit
                            }
                        })
                    }
                    if (entry.code !in NO_SECOND_TRY) {
                        SideButton(stringResource(R.string.try_again), { decide { store.tryAgain(entry.seq) } })
                    }
                    WordButton(stringResource(R.string.discard_change), { discarding = true }, bad = true)
                }
            }
        }
    }
    if (discarding) {
        Question(
            stringResource(R.string.discard_change), stringResource(R.string.discard_change_text),
            stringResource(R.string.discard_change),
            onYes = {
                discarding = false
                decide { store.discard(entry.seq) }
            },
            onNo = { discarding = false }, bad = true,
        )
    }
}

/** For these a second try would get the same answer. */
private val NO_SECOND_TRY = setOf("removed_elsewhere", "file_missing", "too_large", "too_long", "wrong_type", "already_there")

@Composable
private fun nameOf(entry: Entry, mine: Kept?): String = when (mine) {
    is Document -> titleOf(mine) + mine.about.ifBlank { null }?.let { ": $it" }.orEmpty()
    is Customer -> mine.name
    is Price -> mine.name
    is TaxRate -> rateWords(mine)
    is Profile -> stringResource(R.string.business_details)
    is Capture -> stringResource(R.string.note_of, momentWords(mine.recordedAt))
    is Message -> stringResource(R.string.message)
    null -> when {
        entry.op == Op.FILE -> stringResource(R.string.a_file)
        entry.path == "/restore/documents" ->
            entry.body?.let { wire.decodeFromString<LostDocument>(it).number } ?: stringResource(R.string.document)
        else -> stringResource(R.string.a_change)
    }
}

private val labels = mapOf(
    "name" to R.string.name, "company" to R.string.company, "email" to R.string.email, "phone" to R.string.phone,
    "address" to R.string.address, "notes" to R.string.document_notes, "price" to R.string.price,
    "unit" to R.string.unit, "tax_rate_id" to R.string.tax, "also_called" to R.string.also_called,
    "percent" to R.string.percent, "about" to R.string.about, "days" to R.string.days, "lines" to R.string.lines,
    "customer_id" to R.string.customer, "supply_on" to R.string.supply_label, "legal_name" to R.string.legal_name,
    "trading_name" to R.string.trading_name, "tax_number" to R.string.tax_number,
    "payment_words" to R.string.payment_words, "terms" to R.string.terms,
)

/** Both versions, only where they differ. */
@Composable
private fun Versions(mine: Kept, theirs: Kept) {
    val store = LocalServices.current.store
    val currency = currency()
    val names by produceState(emptyMap<String, String>()) {
        val customers = store.list<Customer>(Kind.CUSTOMER).first().associate { it.value.id to it.value.name }
        val rates = store.list<TaxRate>(Kind.TAX_RATE).first().associate { it.value.id to it.value.name }
        value = customers + rates
    }
    fun fields(record: Kept): JsonObject {
        val all = wire.parseToJsonElement(record.forSaving(null)).jsonObject
        return all["profile"]?.jsonObject ?: all
    }

    fun words(name: String, value: JsonElement?): String = when {
        value == null || value is JsonNull -> "-"
        name == "price" -> Money.written((value as JsonPrimitive).content.toLong(), currency)
        value is JsonPrimitive -> names[value.content] ?: value.content.ifEmpty { "-" }
        else -> "…"
    }
    val left = fields(mine)
    val right = fields(theirs)
    Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
        for ((name, value) in left) {
            if (name in listOf("version", "lines") || value == right[name]) continue
            Heading(labels[name]?.let { stringResource(it) } ?: name.replace('_', ' '))
            Text(stringResource(R.string.version_mine, words(name, value)))
            Text(stringResource(R.string.version_theirs, words(name, right[name])))
        }
        if (mine is Document && theirs is Document) {
            // With price and tax: the price of a line from the list is not among what is sent.
            val here = mine.lines.map { lineText(it, mine.currency) }
            val there = theirs.lines.map { lineText(it, theirs.currency) }
            if (here != there) {
                Heading(stringResource(R.string.lines))
                Text(stringResource(R.string.version_mine, here.joinToString("\n").ifEmpty { "-" }))
                Text(stringResource(R.string.version_theirs, there.joinToString("\n").ifEmpty { "-" }))
            }
            Heading(stringResource(R.string.total))
            Text(stringResource(R.string.version_mine, Money.written(mine.total, mine.currency)))
            Text(stringResource(R.string.version_theirs, Money.written(theirs.total, theirs.currency)))
        }
    }
}

/** One line in one row of text: "2 each × £89.50 Kitchen tap, VAT 20%". */
@Composable
private fun lineText(line: Line, currency: String): String {
    val price = line.price?.let { Money.written(it, currency) } ?: stringResource(R.string.no_price)
    val tax = line.taxPercent?.let { stringResource(R.string.rate_words, line.taxName, it) } ?: stringResource(R.string.no_tax)
    return "${quantityWords(line.quantity, line.unit)} × $price ${line.name}, $tax"
}

/** The server was put back from a backup. The owner says what really happened since. */
@Composable
private fun AfterRestore(state: RestoreState) {
    val services = LocalServices.current
    val doing = rememberDoing()
    val open = state.numbers.any { !it.confirmed }
    Column(verticalArrangement = Arrangement.spacedBy(Space.medium)) {
        Notice(stringResource(R.string.restore_title), Tone.WAIT) { Text(stringResource(R.string.restore_text)) }
        doing.trouble?.let { Notice(troubleWords(it), Tone.BAD) }
        if (open) ConfirmNumbers(state, doing)
        for (check in state.checks) {
            if (check.document != null) {
                LostPaper(state, check, checkNotNull(check.document), doing, ready = !open)
                continue
            }
            Block {
                val there by remember(check.id) { services.store.one<Document>(Kind.DOCUMENT, check.documentId.orEmpty()) }
                    .collectAsStateWithLifecycle(null)
                val other = check.mark != "undo" && there?.server?.state in setOf(States.ACCEPTED, States.DECLINED)
                val question = when (check.mark) {
                    "undo" -> R.string.restore_undo
                    "accepted" -> if (other) R.string.restore_declined_there else R.string.restore_accepted
                    "declined" -> if (other) R.string.restore_accepted_there else R.string.restore_declined
                    "paid" -> R.string.restore_paid
                    else -> null
                }
                Heading(check.number)
                Text(stringResource(question ?: R.string.restore_unknown))
                if (question == null) return@Block
                val back = check.mark == "undo"
                Buttons {
                    SideButton(stringResource(if (back) R.string.restore_undo_yes else R.string.restore_right), enabled = !doing.busy && !open, onClick = {
                        doing.ask({ services.online.decide(check.id, true) }) { services.courier.ask() }
                    })
                    SideButton(stringResource(if (back || other) R.string.restore_backup_right else R.string.restore_wrong), enabled = !doing.busy, onClick = {
                        doing.ask({ services.online.decide(check.id, false) }) { services.courier.ask() }
                    })
                }
            }
        }
        val gaps = state.numbers.flatMap { it.missing }
        if (!open && gaps.isNotEmpty()) Text(stringResource(R.string.restore_missing, gaps.joinToString(", ")))
        if (!open && state.checksOpen) {
            MainButton(stringResource(R.string.restore_done), busy = doing.busy, onClick = {
                doing.ask({ services.online.closeCheck() }) { services.courier.ask() }
            })
        }
    }
}

/** An issued document that only this phone still has. Taking it back is like issuing it: look at all of it, then unlock. */
@Composable
private fun LostPaper(state: RestoreState, check: RestoreCheck, lost: LostDocument, doing: Doing, ready: Boolean) {
    val services = LocalServices.current
    val approver = LocalApprover.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val paper = remember(lost) { Restore.paperOf(lost) }
    var shown by rememberSaveable(check.id, check.fingerprint) { mutableStateOf(false) }
    val question = stringResource(
        R.string.unlock_restore, titleOf(paper), Money.written(paper.total, paper.currency), lost.customer.name,
    )
    fun take(approval: Approval) = doing.ask(
        { services.online.decide(check.id, true, approval) },
        refused = { answer ->
            services.courier.ask()
            if (answer.problem.error == "changed_elsewhere") {
                shown = false
                doing.trouble = Trouble("look_again")
                true
            } else {
                openedPage(context, answer.problem)
            }
        },
    ) { services.store.isBack(lost.id) }
    val leaveOut = @Composable {
        SideButton(stringResource(R.string.restore_wrong), enabled = !doing.busy, onClick = {
            doing.ask({ services.online.decide(check.id, false) }) { services.courier.ask() }
        })
    }
    Block {
        Heading(titleOf(paper))
        Text(check.says)
        if (check.cannotPrint.isNotEmpty()) {
            StateWords(stringResource(R.string.restore_letters, check.cannotPrint.joinToString(" ")), Tone.WAIT)
        }
        if (!shown) {
            Buttons {
                SideButton(stringResource(R.string.restore_look), { shown = true })
                leaveOut()
            }
        }
    }
    val quote by produceState<String?>(null, lost.fromQuoteId, state) {
        value = lost.fromQuoteId?.let { id ->
            state.checks.find { it.document?.id == id }?.number
                ?: services.store.find<Document>(Kind.DOCUMENT, id)?.number
        }
    }
    if (shown) {
        WholePaper(paper, quote)
        MainButton(
            stringResource(R.string.restore_take), enabled = ready, busy = doing.busy,
            onClick = {
                scope.launch {
                    when (val answer = approver.approve(question, "restore", check.id, check.fingerprint)) {
                        is Approved.Yes -> take(answer.approval)
                        Approved.Cancelled -> doing.trouble = Trouble("not_unlocked")
                        Approved.NoKey -> take(withoutKey(check.fingerprint))
                    }
                }
            },
        )
        leaveOut()
    }
}

@Composable
private fun ConfirmNumbers(state: RestoreState, doing: Doing) {
    val services = LocalServices.current
    val kinds = listOf(Kinds.QUOTE, Kinds.INVOICE, Kinds.CREDIT_NOTE)
    var typed by rememberSaveable { mutableStateOf<List<String>?>(null) }
    // The highest number that any device has shown so far is a better guess than the backup's.
    val guess by produceState<List<String>?>(null, state) {
        val unsent = services.store.waitingNow().filter { it.path == "/restore/documents" }
            .mapNotNull { entry -> entry.body?.let { wire.decodeFromString<LostDocument>(it) } }
        val lost = unsent + state.checks.mapNotNull { it.document }
        val seen = services.store.list<Document>(Kind.DOCUMENT).first().map { it.value } +
            lost.map { Document(it.id, kind = it.kind, number = it.number) }
        value = kinds.map { kind ->
            val known = state.numbers.find { it.kind == kind }
            val here = seen.filter { it.kind == kind }
                .mapNotNull { it.number?.removePrefix(known?.prefix.orEmpty())?.toIntOrNull() }.maxOrNull() ?: 0
            maxOf(here, (known?.next ?: 1) - 1).toString()
        }
    }
    val values = typed ?: guess ?: return
    val numbers = values.map { it.toIntOrNull() }
    Block {
        Heading(stringResource(R.string.restore_numbers))
        Text(stringResource(R.string.restore_numbers_text))
        for ((at, kind) in kinds.withIndex()) {
            Field(
                kindWords(kind), values[at], keyboard = KeyboardType.Number, longest = 8,
                onChange = { new -> typed = values.toMutableList().also { it[at] = new } },
                hint = state.numbers.find { it.kind == kind }?.prefix,
            )
        }
        MainButton(
            stringResource(R.string.restore_confirm), enabled = null !in numbers, busy = doing.busy,
            onClick = {
                val (quote, invoice, note) = numbers.map { checkNotNull(it) }
                doing.ask({ services.online.lastNumbers(LastNumbers(quote, invoice, note)) }) { services.courier.ask() }
            },
        )
    }
}
