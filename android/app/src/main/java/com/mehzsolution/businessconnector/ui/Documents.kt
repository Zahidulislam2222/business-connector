package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Seen
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.ui.theme.Space
import kotlinx.coroutines.launch

private enum class Filter(val words: Int, val fits: (Document) -> Boolean) {
    OPEN(R.string.filter_open, { it.state in setOf(States.DRAFT, States.ISSUED, States.ACCEPTED) && it.kind != Kinds.CREDIT_NOTE }),
    DRAFTS(R.string.filter_drafts, { it.state == States.DRAFT }),
    UNPAID(R.string.filter_unpaid, { it.kind == Kinds.INVOICE && it.state == States.ISSUED }),
    ALL(R.string.filter_all, { true }),
}

/** A new document that takes its usual values from the business details. */
fun newDocument(kind: String, profile: Profile?) = Document(
    id = Store.newId(),
    kind = kind,
    days = (if (kind == Kinds.QUOTE) profile?.quoteValidDays else profile?.invoiceDueDays) ?: Document("").days,
    currency = profile?.currency ?: "GBP",
    pricesIncludeTax = profile?.pricesIncludeTax == true,
)

@Composable
fun Documents(go: Go) {
    val store = LocalServices.current.store
    val scope = rememberCoroutineScope()
    val all by remember { store.list<Document>(Kind.DOCUMENT) }.collectAsStateWithLifecycle(null)
    val profile by remember { store.profile() }.collectAsStateWithLifecycle(null)
    var filter by rememberSaveable { mutableStateOf(Filter.OPEN) }
    var search by rememberSaveable { mutableStateOf("") }
    val found: List<Seen<Document>>? = remember(all, filter, search) {
        all?.filter {
            val document = it.value
            filter.fits(document) &&
                matches(search, document.number, document.about, document.customer?.name, document.customer?.company)
        }
    }

    fun make(kind: String) {
        scope.launch {
            val document = newDocument(kind, profile?.value)
            store.save(document)
            go.to(At.Draft(document.id))
        }
    }
    Page(
        title = stringResource(R.string.documents), pull = true,
        bottom = {
            Buttons {
                SideButton(stringResource(R.string.new_invoice), { make(Kinds.INVOICE) })
            }
            MainButton(stringResource(R.string.new_quote), { make(Kinds.QUOTE) })
        },
    ) {
        item(key = "filters") {
            Buttons {
                for (each in Filter.entries) {
                    FilterChip(
                        selected = each == filter, onClick = { filter = each },
                        label = { Text(stringResource(each.words)) }, modifier = Modifier.heightIn(min = Space.target),
                    )
                }
            }
        }
        item(key = "search") { Field(stringResource(R.string.search), search, { search = it }) }
        when {
            found == null -> item { Loading() }
            found.isEmpty() && search.isBlank() -> item { Soft(stringResource(R.string.documents_empty)) }
            found.isEmpty() -> item { Soft(stringResource(R.string.nothing_found)) }
        }
        items(found.orEmpty().size, { found.orEmpty()[it].value.id }) { at ->
            val (document, waiting) = found.orEmpty()[at]
            DraftCard(document, waiting, go)
        }
    }
}
