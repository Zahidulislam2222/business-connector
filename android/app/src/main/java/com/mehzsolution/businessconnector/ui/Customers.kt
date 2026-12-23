package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Seen
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.ui.theme.Space
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

fun matches(search: String, vararg texts: String?): Boolean =
    search.isBlank() || texts.any { it?.contains(search.trim(), ignoreCase = true) == true }

@Composable
private fun customers(search: String): List<Seen<Customer>>? {
    val store = LocalServices.current.store
    val all by remember {
        store.list<Customer>(Kind.CUSTOMER).map { list -> list.sortedBy { it.value.name.lowercase() } }
    }.collectAsStateWithLifecycle(null)
    return remember(all, search) {
        all?.filter { matches(search, it.value.name, it.value.company, it.value.address, it.value.phone) }
    }
}

@Composable
fun Customers(go: Go) {
    var search by rememberSaveable { mutableStateOf("") }
    val found = customers(search)
    Page(
        title = stringResource(R.string.customers), gap = ROWS, pull = true,
        bottom = {
            MainButton(
                stringResource(R.string.add_a_customer), { go.to(At.Customer(null)) },
                icon = { Icon(Icons.Filled.Add, null) },
            )
        },
    ) {
        item(key = "search") {
            Field(stringResource(R.string.search), search, { search = it }, Modifier.padding(bottom = Space.medium))
        }
        when {
            found == null -> item { Loading() }
            found.isEmpty() && search.isBlank() -> item { Empty(stringResource(R.string.customers_empty)) }
            found.isEmpty() -> item { Empty(stringResource(R.string.nothing_found)) }
        }
        items(found.orEmpty().size, { found.orEmpty()[it].value.id }) { at ->
            val (customer, waiting) = found.orEmpty()[at]
            ListRow(
                customer.name, below(customer, waiting), { go.to(At.Customer(customer.id)) },
                at, found.orEmpty().size,
            )
        }
    }
}

@Composable
private fun below(customer: Customer, waiting: Boolean): String {
    val place = customer.company.ifBlank { customer.address.lineSequence().first() }
    return listOf(place, if (waiting) stringResource(R.string.saved_on_this_phone) else "")
        .filter(String::isNotBlank).joinToString(". ")
}

@Composable
fun CustomerScreen(go: Go, id: String?) {
    val services = LocalServices.current
    val seen by remember { services.store.one<Customer>(Kind.CUSTOMER, id.orEmpty()) }.collectAsStateWithLifecycle(null)
    var removing by remember { mutableStateOf(false) }
    val known = seen?.value
    if (id != null && known == null) {
        Page(stringResource(R.string.customer), go::back) { item { Soft(stringResource(R.string.gone)) } }
        return
    }
    val opened = rememberOpened(Kind.CUSTOMER, known)
    val form = rememberCustomerForm(opened)
    Page(
        title = stringResource(if (id == null) R.string.add_a_customer else R.string.customer), back = go::back,
        actions = { if (id != null) WordButton(stringResource(R.string.remove), { removing = true }, bad = true) },
        bottom = {
            MainButton(stringResource(R.string.save), enabled = form.complete, onClick = {
                services.scope.launch { services.store.save(form.customer(opened), opened) }
                go.back()
            })
        },
    ) {
        item { CustomerFields(form) }
    }
    if (removing && id != null) {
        Question(
            stringResource(R.string.remove_question, known?.name.orEmpty()), stringResource(R.string.remove_customer_text),
            stringResource(R.string.remove),
            onYes = {
                services.scope.launch { services.store.remove(Kind.CUSTOMER, id) }
                go.back()
            },
            onNo = { removing = false }, bad = true,
        )
    }
}

class CustomerForm(private val fields: Map<String, androidx.compose.runtime.MutableState<String>>) {
    var name by fields.getValue("name")
    var company by fields.getValue("company")
    var email by fields.getValue("email")
    var phone by fields.getValue("phone")
    var address by fields.getValue("address")
    var notes by fields.getValue("notes")
    val emailFits get() = email.isBlank() || EMAIL.matches(email.trim())
    val complete get() = name.isNotBlank() && emailFits

    fun customer(known: Customer?) = (known ?: Customer(Store.newId())).copy(
        name = name.trim(), company = company.trim(), email = email.trim(), phone = phone.trim(),
        address = address.trim(), notes = notes.trim(),
    )

    private companion object {
        val EMAIL = Regex("""[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+""")
    }
}

@Composable
fun rememberCustomerForm(known: Customer?): CustomerForm {
    val start = known ?: Customer("")
    val fields = mapOf(
        "name" to start.name, "company" to start.company, "email" to start.email, "phone" to start.phone,
        "address" to start.address, "notes" to start.notes,
    ).mapValues { (name, value) ->
        androidx.compose.runtime.key(name) { rememberSaveable(known?.id) { mutableStateOf(value) } }
    }
    return remember(known?.id) { CustomerForm(fields) }
}

@Composable
fun CustomerFields(form: CustomerForm) {
    Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
        Field(stringResource(R.string.name), form.name, { form.name = it })
        Field(
            stringResource(R.string.address), form.address, { form.address = it }, longest = 500, lines = 3,
            hint = stringResource(R.string.address_hint),
        )
        Field(stringResource(R.string.phone), form.phone, { form.phone = it }, longest = 40, keyboard = KeyboardType.Phone)
        Field(
            stringResource(R.string.email), form.email, { form.email = it }, longest = 254,
            keyboard = KeyboardType.Email,
            problem = if (form.emailFits) null else stringResource(R.string.email_wrong),
        )
        Field(stringResource(R.string.company), form.company, { form.company = it })
        Field(stringResource(R.string.customer_notes), form.notes, { form.notes = it }, longest = 4000, lines = 2)
    }
}

/** Who a note or a document is for. */
@Composable
fun CustomerChoice(id: String?, enabled: Boolean = true, onPaper: Boolean = false, onChoose: (String?) -> Unit) {
    val store = LocalServices.current.store
    val chosen by remember(id) { store.one<Customer>(Kind.CUSTOMER, id.orEmpty()) }.collectAsStateWithLifecycle(null)
    var choosing by rememberSaveable { mutableStateOf(false) }
    val touch = if (enabled) ({ choosing = true }) else null
    val words: @Composable ColumnScope.() -> Unit = {
        Soft(stringResource(R.string.customer))
        val customer = chosen?.value
        when {
            customer != null -> {
                Heading(customer.name)
                if (customer.address.isNotBlank()) Soft(customer.address)
            }
            else -> Heading(stringResource(if (id == null) R.string.choose_a_customer else R.string.customer_gone))
        }
    }
    if (onPaper) PaperPart(first = true, touch = touch, content = words) else Block(touch = touch, content = words)
    if (choosing) {
        CustomerPicker(close = { choosing = false }, canClear = id != null) {
            onChoose(it)
            choosing = false
        }
    }
}

@Composable
private fun CustomerPicker(close: () -> Unit, canClear: Boolean, onPick: (String?) -> Unit) {
    val services = LocalServices.current
    var search by rememberSaveable { mutableStateOf("") }
    var adding by rememberSaveable { mutableStateOf(false) }
    val found = customers(search).orEmpty()
    val form = rememberCustomerForm(null)
    ModalBottomSheet(onDismissRequest = close, sheetState = rememberFullSheet()) {
        LazyColumn(
            Modifier.padding(horizontal = Space.medium),
            verticalArrangement = Arrangement.spacedBy(Space.small),
        ) {
            if (adding) {
                item { Heading(stringResource(R.string.add_a_customer)) }
                item { CustomerFields(form) }
                item {
                    MainButton(stringResource(R.string.save), enabled = form.complete, onClick = {
                        val customer = form.customer(null)
                        services.scope.launch {
                            services.store.save(customer)
                            onPick(customer.id)
                        }
                    })
                }
                return@LazyColumn
            }
            item { Heading(stringResource(R.string.choose_a_customer)) }
            item { Field(stringResource(R.string.search), search, { search = it }) }
            item {
                SideButton(
                    stringResource(R.string.add_a_customer), { adding = true }, icon = { Icon(Icons.Filled.Add, null) },
                )
            }
            if (canClear) item { WordButton(stringResource(R.string.no_customer), { onPick(null) }) }
            items(found.size, { found[it].value.id }) { at ->
                val (customer, waiting) = found[at]
                ListRow(customer.name, below(customer, waiting), { onPick(customer.id) })
            }
        }
    }
}
