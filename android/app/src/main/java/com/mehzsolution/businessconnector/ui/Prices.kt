package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Seen
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.rules.Money
import com.mehzsolution.businessconnector.rules.Numbers
import com.mehzsolution.businessconnector.rules.Price
import com.mehzsolution.businessconnector.rules.TaxRate
import com.mehzsolution.businessconnector.ui.theme.Space
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

@Composable
fun taxRates(): List<Seen<TaxRate>> {
    val store = LocalServices.current.store
    return remember {
        store.list<TaxRate>(Kind.TAX_RATE).map { all -> all.sortedBy { it.value.name.lowercase() } }
    }.collectAsStateWithLifecycle(emptyList()).value
}

@Composable
fun priceList(search: String): List<Seen<Price>>? {
    val store = LocalServices.current.store
    val all by remember {
        store.list<Price>(Kind.PRICE).map { list -> list.sortedBy { it.value.name.lowercase() } }
    }.collectAsStateWithLifecycle(null)
    return remember(all, search) { all?.filter { matches(search, it.value.name, it.value.alsoCalled) } }
}

@Composable
fun currency(): String {
    val store = LocalServices.current.store
    val profile by remember { store.profile() }.collectAsStateWithLifecycle(null)
    return profile?.value?.currency ?: "GBP"
}

@Composable
fun rateWords(rate: TaxRate) = stringResource(R.string.rate_words, rate.name, rate.percent)

@Composable
fun Prices(go: Go) {
    var search by rememberSaveable { mutableStateOf("") }
    val found = priceList(search)
    val rates = taxRates().associate { it.value.id to it.value }
    val currency = currency()
    Page(
        title = stringResource(R.string.prices), gap = ROWS, pull = true,
        actions = { WordButton(stringResource(R.string.tax_rates), { go.to(At.TaxRates) }) },
        bottom = {
            MainButton(
                stringResource(R.string.add_a_price), { go.to(At.Price(null)) }, icon = { Icon(Icons.Filled.Add, null) },
            )
        },
    ) {
        item(key = "search") {
            Field(stringResource(R.string.search), search, { search = it }, Modifier.padding(bottom = Space.medium))
        }
        when {
            found == null -> item { Loading() }
            found.isEmpty() && search.isBlank() -> item { Empty(stringResource(R.string.prices_empty)) }
            found.isEmpty() -> item { Empty(stringResource(R.string.nothing_found)) }
        }
        items(found.orEmpty().size, { found.orEmpty()[it].value.id }) { at ->
            val (price, waiting) = found.orEmpty()[at]
            val large = LocalDensity.current.fontScale > LARGE
            val money = Money.written(price.price, currency)
            val per = priceWords(price, currency)
            val below = listOf(
                if (large) per else per.removePrefix(money).trim(),
                price.taxRateId?.let(rates::get)?.let { rateWords(it) } ?: stringResource(R.string.no_tax),
                if (waiting) stringResource(R.string.saved_on_this_phone) else "",
            )
            ListRow(price.name, below.filter(String::isNotBlank).joinToString(". "), { go.to(At.Price(price.id)) }, at, found.orEmpty().size) {
                if (!large) Text(money, style = MaterialTheme.typography.headlineSmall, softWrap = false)
            }
        }
    }
}

@Composable
fun PriceScreen(go: Go, id: String?) {
    val services = LocalServices.current
    val seen by remember { services.store.one<Price>(Kind.PRICE, id.orEmpty()) }.collectAsStateWithLifecycle(null)
    val known = seen?.value
    if (id != null && known == null) {
        Page(stringResource(R.string.price_item), go::back) { item { Soft(stringResource(R.string.gone)) } }
        return
    }
    val opened = rememberOpened(Kind.PRICE, known)
    val currency = currency()
    val rates = taxRates()
    var name by rememberSaveable { mutableStateOf(opened?.name.orEmpty()) }
    var unit by rememberSaveable { mutableStateOf(opened?.unit ?: EACH) }
    var amount by rememberSaveable { mutableStateOf(opened?.let { Money.plain(it.price) }.orEmpty()) }
    var also by rememberSaveable { mutableStateOf(opened?.alsoCalled.orEmpty()) }
    // With one tax rate there is nothing to choose for a new price, only to take away.
    var chosen by rememberSaveable { mutableStateOf(opened?.taxRateId) }
    var touched by rememberSaveable { mutableStateOf(opened != null) }
    var removing by remember { mutableStateOf(false) }
    val rate = if (touched) chosen else rates.singleOrNull()?.value?.id
    val read = Money.read(amount, currency)
    Page(
        title = stringResource(if (id == null) R.string.add_a_price else R.string.price_item), back = go::back,
        actions = { if (id != null) WordButton(stringResource(R.string.remove), { removing = true }, bad = true) },
        bottom = {
            MainButton(
                stringResource(R.string.save), enabled = name.isNotBlank() && unit.isNotBlank() && read != null,
                onClick = {
                    val price = (opened ?: Price(Store.newId())).copy(
                        name = name.trim(), unit = unit.trim(), price = checkNotNull(read), taxRateId = rate,
                        alsoCalled = also.trim(),
                    )
                    services.scope.launch { services.store.save(price, opened) }
                    go.back()
                },
            )
        },
    ) {
        item { Field(stringResource(R.string.price_name), name, { name = it }) }
        item { MoneyField(stringResource(R.string.price_amount, Money.sign(currency)), amount, read, { amount = it }) }
        item { Field(stringResource(R.string.unit), unit, { unit = it }, longest = 20, hint = stringResource(R.string.unit_hint)) }
        item {
            RateChoice(rates, rate) {
                chosen = it
                touched = true
            }
        }
        item {
            Field(
                stringResource(R.string.also_called), also, { also = it }, longest = 300,
                hint = stringResource(R.string.also_called_hint),
            )
        }
    }
    if (removing && id != null) {
        Question(
            stringResource(R.string.remove_question, known?.name.orEmpty()), stringResource(R.string.remove_price_text),
            stringResource(R.string.remove),
            onYes = {
                services.scope.launch { services.store.remove(Kind.PRICE, id) }
                go.back()
            },
            onNo = { removing = false }, bad = true,
        )
    }
}

@Composable
fun MoneyField(label: String, value: String, read: Long?, onChange: (String) -> Unit) {
    val wrong = value.isNotBlank() && read == null
    Field(
        label, value, onChange, longest = 16, keyboard = KeyboardType.Decimal,
        problem = if (wrong) stringResource(R.string.amount_wrong) else null,
    )
}

@Composable
fun RateChoice(rates: List<Seen<TaxRate>>, chosen: String?, onChoose: (String?) -> Unit) {
    Column {
        Heading(stringResource(R.string.tax))
        Option(stringResource(R.string.no_tax), chosen == null, { onChoose(null) })
        for ((rate, _) in rates) Option(rateWords(rate), chosen == rate.id, { onChoose(rate.id) })
        if (rates.isEmpty()) Soft(stringResource(R.string.tax_rates_none))
    }
}

@Composable
fun TaxRates(go: Go) {
    val services = LocalServices.current
    val rates = taxRates()
    var editing by remember { mutableStateOf<TaxRate?>(null) }
    Page(
        title = stringResource(R.string.tax_rates), back = go::back, gap = ROWS,
        bottom = {
            MainButton(
                stringResource(R.string.add_a_tax_rate), { editing = TaxRate(Store.newId(), percent = "") },
                icon = { Icon(Icons.Filled.Add, null) },
            )
        },
    ) {
        item { Soft(stringResource(R.string.tax_rates_about), Modifier.padding(bottom = Space.medium)) }
        items(rates.size, { rates[it].value.id }) { at ->
            val (rate, waiting) = rates[at]
            val below = if (waiting) stringResource(R.string.saved_on_this_phone) else ""
            ListRow(rateWords(rate), below, { editing = rate }, at, rates.size)
        }
    }
    val rate = editing ?: return
    var name by remember(rate) { mutableStateOf(rate.name) }
    var percent by remember(rate) { mutableStateOf(rate.percent) }
    val read = Numbers.percent(percent)
    val known = rates.any { it.value.id == rate.id }
    androidx.compose.material3.AlertDialog(
        onDismissRequest = { editing = null },
        title = { Text(stringResource(if (known) R.string.tax_rate else R.string.add_a_tax_rate)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
                Field(stringResource(R.string.tax_rate_name), name, { name = it }, longest = 40)
                Field(
                    stringResource(R.string.percent), percent, { percent = it }, longest = 7,
                    keyboard = KeyboardType.Decimal,
                    problem = if (percent.isNotBlank() && read == null) stringResource(R.string.percent_wrong) else null,
                )
                if (known) {
                    WordButton(stringResource(R.string.remove), bad = true, onClick = {
                        services.scope.launch { services.store.remove(Kind.TAX_RATE, rate.id) }
                        editing = null
                    })
                }
            }
        },
        confirmButton = {
            WordButton(stringResource(R.string.save), enabled = name.isNotBlank() && read != null, onClick = {
                val changed = rate.copy(name = name.trim(), percent = checkNotNull(read))
                services.scope.launch { services.store.save(changed, rate.takeIf { known }) }
                editing = null
            })
        },
        dismissButton = { WordButton(stringResource(R.string.go_back), { editing = null }) },
    )
}

/** The unit of what is counted. */
const val EACH = "each"

@Composable
fun priceWords(price: Price, currency: String): String {
    val money = Money.written(price.price, currency)
    return if (price.unit.isBlank() || price.unit == EACH) {
        stringResource(R.string.price_each, money)
    } else {
        stringResource(R.string.price_per, money, price.unit)
    }
}
