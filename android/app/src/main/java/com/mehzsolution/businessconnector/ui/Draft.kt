package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.rules.Can
import com.mehzsolution.businessconnector.rules.Config
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Heard
import com.mehzsolution.businessconnector.rules.HeardLine
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.Line
import com.mehzsolution.businessconnector.rules.Money
import com.mehzsolution.businessconnector.rules.Numbers
import com.mehzsolution.businessconnector.rules.Price
import com.mehzsolution.businessconnector.rules.PriceFrom
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.rules.TaxRate
import com.mehzsolution.businessconnector.rules.lineFrom
import com.mehzsolution.businessconnector.rules.linesFrom
import com.mehzsolution.businessconnector.rules.missingIn
import com.mehzsolution.businessconnector.rules.whatCan
import com.mehzsolution.businessconnector.ui.theme.Space
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.util.Locale
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

private const val LINES_MAX = 100
private const val DAYS_MAX = 365

@Composable
fun DraftScreen(go: Go, id: String) {
    val services = LocalServices.current
    val store = services.store
    val seen by remember { store.one<Document>(Kind.DOCUMENT, id) }.collectAsStateWithLifecycle(null)
    val waiting by remember { store.waiting() }.collectAsStateWithLifecycle(emptyList())
    val config by remember { store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    var line by rememberSaveable { mutableStateOf<String?>(null) } // the id of the line that is open; "" is a new one
    var adding by rememberSaveable { mutableStateOf(false) }
    var words by rememberSaveable { mutableStateOf(false) }
    var discarding by remember { mutableStateOf(false) }
    val document = seen?.value

    // Names, prices and what is missing can have changed without a new version of the draft.
    LaunchedEffect(Unit) {
        val now = store.one<Document>(Kind.DOCUMENT, id).first()
        if (now?.waiting == false && now.value.state == States.DRAFT) services.online.document(id)
    }
    LaunchedEffect(document?.state) {
        if (document != null && document.state != States.DRAFT) go.instead(At.Paper(id)) // issued on another device
    }
    if (document == null || document.state != States.DRAFT) {
        Page(stringResource(R.string.draft), go::back) { item { Soft(stringResource(R.string.gone)) } }
        return
    }
    // The server copies the lines of a quote or an invoice. Until it did, there is nothing here to change.
    val copying = seen?.server == null && (document.fromQuoteId != null || document.correctsId != null)
    val can = whatCan(document.kind, document.state)
    val edit = Can.EDIT in can && !copying
    val parked = waiting.any { it.parked && it.record == Kind.DOCUMENT.key(id) }
    val final = seen?.waiting == false

    fun change(opened: Document = document, how: (Document) -> Document) {
        services.scope.launch { store.changeDraft(opened, how) }
    }
    val needsYou = needsYou()
    val room = document.lines.size < (config?.linesMax ?: LINES_MAX)
    Page(
        title = titleOf(document), back = go::back, gap = 0.dp,
        actions = { WordButton(stringResource(R.string.discard), { discarding = true }, bad = true) },
        bottom = { MainButton(stringResource(R.string.look_and_issue), { go.to(At.Issue(id)) }, enabled = !copying) },
    ) {
        if (parked && needsYou != null) apart { NeedsYouBanner(needsYou, go) }
        if (copying) apart { Notice(stringResource(R.string.draft_copying), Tone.WAIT) }
        if (document.madeBy == "ai") apart { MadeByAi(document) }
        if (document.madeBy == "claude") apart { Notice(stringResource(R.string.made_by_claude), Tone.WAIT) }
        document.suggestion?.let { apart { Suggestion(document, it) { how -> change(how = how) } } }
        // From here to the total it is one paper.
        item { CustomerChoice(document.customerId, edit, onPaper = true) { chosen ->
            change { it.copy(customerId = chosen, customer = null) }
        } }
        item { DraftWords(document, touch = if (edit) ({ words = true }) else null) }
        lines(document, edit, { line = it }) { how -> change(how = how) }
        if (edit) {
            item {
                PaperPart {
                    Buttons {
                        SideButton(
                            stringResource(R.string.add_from_list), { adding = true }, enabled = room,
                            icon = { Icon(Icons.Filled.Add, null) },
                        )
                        SideButton(stringResource(R.string.add_by_hand), { line = "" }, enabled = room)
                    }
                }
            }
        }
        apart { Sums(document, final) }
        val missing = if (final) document.missing else missingIn(document)
        if (missing.isNotEmpty()) item { Missing(missing, document.cannotPrint, go) }
    }
    line?.let { open ->
        val opened = checkNotNull(rememberOpened(Kind.DOCUMENT, document))
        val known = opened.lines.find { it.id == open }
        LineSheet(opened, known, close = { line = null }) { changed ->
            line = null
            change(opened) { draft ->
                val rest = draft.lines.filter { it.id != open }
                when {
                    changed == null -> draft.copy(lines = rest)
                    known == null -> draft.copy(lines = draft.lines + changed)
                    else -> draft.copy(lines = draft.lines.map { if (it.id == open) changed else it })
                }
            }
        }
    }
    if (adding) {
        FromList(document.currency, close = { adding = false }) { price, rate ->
            adding = false
            change { it.copy(lines = it.lines + lineFrom(price, rate, Store.newId())) }
        }
    }
    if (words) {
        val opened = checkNotNull(rememberOpened(Kind.DOCUMENT, document))
        WordsSheet(opened, close = { words = false }) { how ->
            words = false
            change(opened, how)
        }
    }
    if (discarding) {
        Question(
            stringResource(R.string.discard_title), stringResource(R.string.discard_text),
            stringResource(R.string.discard),
            onYes = {
                services.scope.launch { store.remove(Kind.DOCUMENT, id) }
                go.back()
            },
            onNo = { discarding = false }, bad = true,
        )
    }
}

/** A part of the page with room below it. */
private fun LazyListScope.apart(content: @Composable () -> Unit) =
    item { Box(Modifier.padding(bottom = Space.medium)) { content() } }

/** What was heard, matched and unsure. A draft of AI keeps this mark until it is issued. */
@Composable
private fun MadeByAi(document: Document) {
    val services = LocalServices.current
    val store = services.store
    val said by remember { store.watch(Values.saidWrong(document.id)) }.collectAsStateWithLifecycle(null)
    var open by rememberSaveable { mutableStateOf(false) }
    val heard = document.heard
    Notice(stringResource(R.string.made_by_ai), Tone.WAIT) {
        if (heard != null) {
            heard.doubts.forEach { StateWords(it, Tone.WAIT) }
            if (open) {
                Heading(stringResource(R.string.heard))
                Text(heard.text)
                if (heard.customer.isNotBlank()) Soft(stringResource(R.string.heard_customer, heard.customer))
            }
        }
        Buttons {
            if (heard != null) {
                SideButton(stringResource(if (open) R.string.hide_heard else R.string.show_heard), { open = !open })
            }
            if (said == null) {
                SideButton(stringResource(R.string.draft_was_wrong), {
                    services.scope.launch { store.saidWrong(document) }
                })
            }
        }
        if (said != null) Soft(stringResource(R.string.draft_was_wrong_thanks))
    }
}

/** AI was slower than the owner. Its result is offered and changes nothing by itself. */
@Composable
private fun Suggestion(document: Document, suggestion: Heard, change: ((Document) -> Document) -> Unit) {
    val services = LocalServices.current
    val store = services.store
    val name = Values.suggestion(document.id)
    val mark = suggestion.lines.joinToString { it.line }.ifEmpty { suggestion.text }
    val done by remember { store.watch(name) }.collectAsStateWithLifecycle(mark)
    if (done == mark) return
    Notice(stringResource(R.string.suggestion_title), Tone.WAIT) {
        for (line in suggestion.lines) {
            Text("${quantityWords(line.quantity, line.unit)}  ${line.name.ifBlank { line.said }}")
        }
        suggestion.doubts.forEach { StateWords(it, Tone.WAIT) }
        Buttons {
            SideButton(stringResource(R.string.suggestion_use), {
                services.scope.launch {
                    val prices = store.list<Price>(Kind.PRICE).first().associate { it.value.id to it.value }
                    val rates = store.list<TaxRate>(Kind.TAX_RATE).first().associate { it.value.id to it.value }
                    val new = linesFrom(suggestion, prices, rates)
                    change { draft ->
                        val old = draft.lines.map { it.id }.toSet()
                        draft.copy(
                            about = draft.about.ifBlank { suggestion.about },
                            lines = draft.lines + new.filter { it.id !in old },
                        )
                    }
                    store.put(name, mark)
                }
            })
            WordButton(stringResource(R.string.suggestion_no), { services.scope.launch { store.put(name, mark) } })
        }
    }
}

@Composable
private fun DraftWords(document: Document, touch: (() -> Unit)?) {
    PaperPart(touch = touch) {
        Soft(stringResource(R.string.about))
        if (document.about.isBlank()) Text(stringResource(R.string.about_empty)) else Heading(document.about)
        if (document.kind != Kinds.CREDIT_NOTE) {
            val days = if (document.kind == Kinds.QUOTE) R.plurals.valid_days else R.plurals.due_days
            Soft(pluralStringResource(days, document.days, document.days))
        }
        document.supplyOn?.let { Soft(stringResource(R.string.supply_on, dayWords(it))) }
        if (document.notes.isNotBlank()) Text(document.notes)
        if (document.reason.isNotBlank()) Text(stringResource(R.string.reason_of, document.reason))
    }
}

private fun LazyListScope.lines(
    document: Document,
    edit: Boolean,
    open: (String) -> Unit,
    change: ((Document) -> Document) -> Unit,
) {
    val heard = document.heard?.lines.orEmpty().associateBy { it.line }
    items(document.lines.size, { document.lines[it].id }) { at ->
        val line = document.lines[at]
        PaperPart(touch = if (edit) ({ open(line.id) }) else null) {
            LineWords(line, document.currency)
            LineDoubts(line, heard[line.id])
            val newer = line.newerPrice
            if (newer != null) {
                StateMark(stringResource(R.string.newer_price, Money.written(newer, document.currency)), Tone.WAIT)
                if (edit) {
                    SideButton(stringResource(R.string.newer_price_take, Money.written(newer, document.currency)), {
                        change { draft ->
                            draft.copy(
                                lines = draft.lines.map {
                                    if (it.id == line.id) it.copy(price = newer, newerPrice = null) else it
                                },
                            )
                        }
                    })
                }
            }
        }
    }
}

@Composable
fun LineWords(line: Line, currency: String) {
    val price = line.price?.let { Money.written(it, currency) }
    val left = quantityWords(line.quantity, line.unit) + (price?.let { " × $it" } ?: "")
    val tax = line.taxPercent?.let { stringResource(R.string.rate_words, line.taxName, it) }
        ?: stringResource(R.string.no_tax)
    val amount = line.amount?.let { Money.written(it, currency) }
    if (amount == null || LocalDensity.current.fontScale > LARGE) {
        Text(line.name, style = MaterialTheme.typography.titleMedium)
        if (amount != null) Text(amount, style = MaterialTheme.typography.titleMedium)
    } else {
        Row(horizontalArrangement = Arrangement.spacedBy(Space.medium)) {
            Text(line.name, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
            Text(amount, style = MaterialTheme.typography.titleMedium, softWrap = false)
        }
    }
    Soft("$left. $tax")
}

@Composable
private fun LineDoubts(line: Line, heard: HeardLine?) {
    if (line.price == null) StateMark(stringResource(R.string.missing_line_without_price), Tone.BAD)
    if (heard == null) return
    if (!heard.matched && line.itemId == null) StateMark(stringResource(R.string.not_in_list), Tone.WAIT)
    if (heard.unsure) StateMark(stringResource(R.string.ai_not_sure), Tone.WAIT)
    if (heard.said.isNotBlank()) Soft(stringResource(R.string.said, heard.said))
}

/** The sums of a document. Until the server worked them out, they are only this phone's own. */
@Composable
fun Sums(document: Document, final: Boolean) {
    PaperPart(last = true) {
        val money = { amount: Long -> Money.written(amount, document.currency) }
        if (document.taxes.isNotEmpty()) {
            Pair(stringResource(R.string.net), money(document.net))
            for (tax in document.taxes) {
                Pair(stringResource(R.string.tax_on, tax.percent, money(tax.net)), money(tax.tax))
            }
        }
        Total(stringResource(R.string.total), money(document.total))
        if (!final) StateMark(stringResource(R.string.not_final), Tone.WAIT)
    }
}

@Composable
fun Missing(codes: List<String>, letters: List<String>, go: Go) {
    Notice(stringResource(R.string.missing_title), Tone.WAIT) {
        for (code in codes) {
            Text(if (code == "letters_not_printable") lettersWords(letters) else troubleWords(code))
        }
        if ("business_details_missing" in codes || "tax_number_missing" in codes) {
            SideButton(stringResource(R.string.business_details), { go.to(At.Business) })
        }
        if ("numbers_not_confirmed" in codes || "restore_check_open" in codes) {
            SideButton(stringResource(R.string.needs_you), { go.to(At.NeedsYou) })
        }
    }
}

@Composable
private fun LineSheet(document: Document, known: Line?, close: () -> Unit, done: (Line?) -> Unit) {
    val rates = taxRates()
    val start = known ?: Line("")
    var name by rememberSaveable { mutableStateOf(start.name) }
    var quantity by rememberSaveable { mutableStateOf(start.quantity) }
    var unit by rememberSaveable { mutableStateOf(start.unit) }
    var amount by rememberSaveable { mutableStateOf(start.price?.let(Money::plain).orEmpty()) }
    // With one tax rate there is nothing to choose for a new line, only to take away.
    var chosenRate by rememberSaveable { mutableStateOf(start.taxRateId) }
    var touched by rememberSaveable { mutableStateOf(known != null) }
    val rate = if (touched) chosenRate else rates.singleOrNull()?.value?.id
    val count = Numbers.quantity(quantity)
    val price = Money.read(amount, document.currency)
    val fits = name.isNotBlank() && count != null && (amount.isBlank() || price != null)
    Sheet(close) {
        item { Heading(stringResource(if (known == null) R.string.add_by_hand else R.string.line)) }
        item { Field(stringResource(R.string.line_name), name, { name = it }, longest = 300) }
        item {
            Field(
                stringResource(R.string.quantity), quantity, { quantity = it }, longest = 11,
                keyboard = KeyboardType.Decimal,
                problem = if (count == null) stringResource(R.string.quantity_wrong) else null,
            )
        }
        item { Field(stringResource(R.string.unit), unit, { unit = it }, longest = 20, hint = stringResource(R.string.unit_hint)) }
        item {
            MoneyField(stringResource(R.string.price_amount, Money.sign(document.currency)), amount, price, { amount = it })
        }
        item {
            RateChoice(rates, rate) {
                chosenRate = it
                touched = true
            }
        }
        item {
            MainButton(stringResource(R.string.done), enabled = fits, onClick = {
                val chosen = rates.find { it.value.id == rate }?.value
                // A rate that is not in the list any more stays with the line until the owner chooses another one.
                val sameTax = rate == start.taxRateId
                // A price that was not touched stays the one from the list.
                val source = when {
                    price == null -> PriceFrom.NONE
                    start.priceFrom == PriceFrom.LIST && price == start.price -> PriceFrom.LIST
                    else -> PriceFrom.TYPED
                }
                done(
                    start.copy(
                        id = known?.id ?: Store.newId(), name = name.trim(), quantity = checkNotNull(count),
                        unit = unit.trim(), price = price, priceFrom = source, taxRateId = rate,
                        itemId = start.itemId.takeIf { source == PriceFrom.LIST },
                        newerPrice = start.newerPrice.takeIf { source == PriceFrom.LIST },
                        taxName = if (sameTax) start.taxName else chosen?.name.orEmpty(),
                        taxPercent = if (sameTax) start.taxPercent else chosen?.percent,
                    ),
                )
            })
        }
        if (known != null) {
            item { WordButton(stringResource(R.string.remove_line), { done(null) }, bad = true) }
        }
    }
}

@Composable
private fun FromList(currency: String, close: () -> Unit, pick: (Price, TaxRate?) -> Unit) {
    var search by rememberSaveable { mutableStateOf("") }
    val found = priceList(search).orEmpty()
    val rates = taxRates().associate { it.value.id to it.value }
    Sheet(close) {
        item { Heading(stringResource(R.string.add_from_list)) }
        item { Field(stringResource(R.string.search), search, { search = it }) }
        if (found.isEmpty()) item { Soft(stringResource(R.string.nothing_found)) }
        items(found.size, { found[it].value.id }) { at ->
            val price = found[at].value
            val below = priceWords(price, currency)
            ListRow(price.name, below, { pick(price, price.taxRateId?.let(rates::get)) })
        }
    }
}

@Composable
private fun WordsSheet(document: Document, close: () -> Unit, done: ((Document) -> Document) -> Unit) {
    var about by rememberSaveable { mutableStateOf(document.about) }
    var notes by rememberSaveable { mutableStateOf(document.notes) }
    var days by rememberSaveable { mutableStateOf(document.days.toString()) }
    var supply by rememberSaveable { mutableStateOf(document.supplyOn?.let(::typedDay).orEmpty()) }
    val count = days.toIntOrNull()?.takeIf { it in 0..DAYS_MAX }
    val day = readDay(supply)
    Sheet(close) {
        item { Field(stringResource(R.string.about), about, { about = it }, longest = 300, hint = stringResource(R.string.about_empty)) }
        if (document.kind != Kinds.CREDIT_NOTE) item {
            Field(
                stringResource(if (document.kind == Kinds.QUOTE) R.string.valid_days_label else R.string.due_days_label),
                days, { days = it }, longest = 3, keyboard = KeyboardType.Number,
                problem = if (count == null) stringResource(R.string.days_wrong) else null,
            )
        }
        item {
            Field(
                stringResource(R.string.supply_label), supply, { supply = it }, longest = 10,
                hint = stringResource(R.string.supply_hint),
                problem = if (supply.isNotBlank() && day == null) stringResource(R.string.day_wrong) else null,
            )
        }
        item { Field(stringResource(R.string.document_notes), notes, { notes = it }, longest = 2000, lines = 3) }
        item {
            MainButton(
                stringResource(R.string.done), enabled = count != null && (supply.isBlank() || day != null),
                onClick = {
                    done {
                        it.copy(
                            about = about.trim(), notes = notes.trim(), days = checkNotNull(count),
                            supplyOn = day?.toString(),
                        )
                    }
                },
            )
        }
    }
}

private val typed = DateTimeFormatter.ofPattern("d/M/yyyy", Locale.UK)

private fun typedDay(day: String) = LocalDate.parse(day).format(typed)

private fun readDay(text: String): LocalDate? = try {
    LocalDate.parse(text.trim(), typed)
} catch (_: DateTimeParseException) {
    null
}

@Composable
fun Sheet(close: () -> Unit, content: LazyListScope.() -> Unit) {
    ModalBottomSheet(onDismissRequest = close, sheetState = rememberFullSheet()) {
        LazyColumn(
            Modifier.padding(horizontal = Space.medium),
            verticalArrangement = Arrangement.spacedBy(Space.small),
            content = {
                content()
                item { Column(Modifier.padding(bottom = Space.medium)) {} }
            },
        )
    }
}
