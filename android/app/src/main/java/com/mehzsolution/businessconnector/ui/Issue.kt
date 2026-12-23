package com.mehzsolution.businessconnector.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.core.net.toUri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.mehzsolution.businessconnector.BuildConfig
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.Services
import com.mehzsolution.businessconnector.data.Answer
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.needs
import com.mehzsolution.businessconnector.rules.Approval
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.Money
import com.mehzsolution.businessconnector.rules.Problem
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.ui.theme.Space
import java.util.Locale
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

/** Holds the paper that is on the screen, so that only its own fingerprint can be signed. */
class IssueModel(private val services: Services, private val id: String) : ViewModel() {
    var shown by mutableStateOf<Document?>(null)
        private set
    var busy by mutableStateOf(false)
        private set
    var trouble by mutableStateOf<Trouble?>(null)
    var mustConfirm by mutableStateOf(false)
        private set

    /** The answer to this one got lost. Asking again gives the first answer, never a second number. */
    var unanswered by mutableStateOf<Pair<Approval, Boolean>?>(null)
        private set
    var page by mutableStateOf<String?>(null)
        private set

    init {
        load(null)
    }

    /** What waits on this phone goes first: the paper comes from the server's copy. */
    fun load(why: Trouble?) = work {
        trouble = why
        services.sync.endPauses()
        services.sync.run(quick = true)
        val document = services.store.find<Document>(Kind.DOCUMENT, id)
        val about = document?.needs().orEmpty() + Kind.DOCUMENT.key(id)
        val before = services.store.waitingNow().filter {
            it.record in about || it.record.startsWith(Kind.PROFILE.word)
        }
        if (before.isNotEmpty()) {
            trouble = Trouble(if (before.any { it.parked }) "parked_first" else "no_signal")
            return@work
        }
        if (detailsLost()) return@work
        when (val answer = services.online.document(id)) {
            is Answer.Done -> {
                shown = answer.value
                mustConfirm = answer.value.detailsChanged
            }
            is Answer.No -> trouble = Trouble(answer.problem.error, answer.problem.message)
            Answer.NoSignal -> trouble = Trouble("no_signal")
            Answer.Stopped -> trouble = Trouble("stopped")
        }
    }

    /** The paper would name the older account. */
    private suspend fun detailsLost(): Boolean {
        if (services.store.lostDetails().first() == null) return false
        shown = null
        trouble = Trouble("details_lost")
        return true
    }

    /** The owner comes back, perhaps from a decision that this paper waited for. */
    fun lookAgain() {
        val code = trouble?.code
        if (code == "parked_first" || code == "details_lost" || shown?.missing?.isNotEmpty() == true) load(null)
    }

    fun issue(approval: Approval, confirmed: Boolean) = work {
        trouble = null
        // An answer that got lost is asked for again in any case: it may be issued already.
        if (unanswered == null && detailsLost()) return@work
        when (val answer = services.online.issue(id, approval, confirmed)) {
            is Answer.Done -> {
                unanswered = null
                shown = answer.value
                services.courier.ask() // the PDF follows
            }
            is Answer.No -> {
                unanswered = null
                refused(answer)
            }
            Answer.NoSignal -> {
                unanswered = approval to confirmed
                trouble = Trouble("issue_unanswered")
            }
            Answer.Stopped -> trouble = Trouble("stopped")
        }
    }

    private fun refused(answer: Answer.No) {
        val problem = answer.problem
        when (problem.error) {
            "use_web_page" -> page = problem.page
            "confirm_details" -> {
                mustConfirm = true
                trouble = Trouble("confirm_details", problem.message)
            }
            // Never sign what was not on the screen: show the fresh copy first.
            "changed_elsewhere", "not_ready", "already_issued" -> {
                busy = false
                load(Trouble(problem.error, problem.message))
            }
            else -> trouble = Trouble(problem.error, problem.message)
        }
    }

    fun pageOpened() {
        page = null
    }

    private fun work(what: suspend () -> Unit) {
        if (busy) return
        busy = true
        viewModelScope.launch {
            try {
                what()
            } finally {
                busy = false
            }
        }
    }
}

@Composable
fun IssueScreen(go: Go, id: String) {
    val services = LocalServices.current
    val approver = LocalApprover.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val model = viewModel { IssueModel(services, id) }
    val document = model.shown
    // The tick is for the details that are on the screen, not for those that come after them.
    var ticked by rememberSaveable(document?.fingerprint) { mutableStateOf(false) }
    LaunchedEffect(Unit) { model.lookAgain() }
    LaunchedEffect(document?.state) {
        if (document != null && document.state != States.DRAFT) go.instead(At.Paper(id))
    }
    LaunchedEffect(model.page) {
        model.page?.let {
            openPage(context, it)
            model.pageOpened()
        }
    }
    val total = document?.let { Money.written(it.total, it.currency) }.orEmpty()
    val kind = document?.let { kindWords(it.kind).lowercase(Locale.UK) }.orEmpty()
    val question = stringResource(R.string.unlock_issue, kind, total, document?.customer?.name.orEmpty())
    val ready = document != null && document.missing.isEmpty() && (!model.mustConfirm || ticked)
    Page(
        title = stringResource(R.string.look_and_issue), back = go::back,
        bottom = {
            val lost = model.unanswered
            if (lost != null) {
                MainButton(stringResource(R.string.ask_again), busy = model.busy, onClick = {
                    model.issue(lost.first, lost.second)
                })
            } else {
                MainButton(stringResource(R.string.issue), enabled = ready, busy = model.busy, onClick = {
                    val paper = checkNotNull(document)
                    scope.launch {
                        when (val answer = approver.approve(question, "issue", id, paper.fingerprint)) {
                            is Approved.Yes -> model.issue(answer.approval, model.mustConfirm && ticked)
                            Approved.Cancelled -> model.trouble = Trouble("not_unlocked")
                            // Without a key the server names the page on which it can be done.
                            Approved.NoKey -> model.issue(withoutKey(paper.fingerprint), ticked)
                        }
                    }
                })
            }
        },
    ) {
        model.trouble?.let { trouble ->
            item {
                Notice(issueWords(trouble), Tone.BAD) {
                    when (trouble.code) {
                        "parked_first", "details_lost" -> SideButton(stringResource(R.string.needs_you), { go.to(At.NeedsYou) })
                        "issue_unanswered", "not_unlocked", "confirm_details" -> Unit
                        else -> SideButton(stringResource(R.string.load_again), { model.load(null) })
                    }
                }
            }
        }
        if (document == null) {
            if (model.busy) item { Loading() }
            return@Page
        }
        item { Soft(stringResource(R.string.issue_about)) }
        if (document.madeBy == "ai") item { Notice(stringResource(R.string.made_by_ai), Tone.WAIT) }
        if (document.missing.isNotEmpty()) item { Missing(document.missing, document.cannotPrint, go) }
        if (model.mustConfirm) {
            item {
                Notice(stringResource(R.string.details_changed), Tone.BAD) {
                    val own = document.business
                    Text(stringResource(R.string.is_now, stringResource(R.string.legal_name), own.legalName))
                    Text(stringResource(R.string.is_now, stringResource(R.string.tax_number), own.taxNumber))
                    Text(stringResource(R.string.is_now, stringResource(R.string.payment_words), own.paymentWords))
                    Tick(stringResource(R.string.details_checked), ticked, { ticked = it })
                }
            }
        }
        item { WholePaper(document) }
    }
}

@Composable
private fun issueWords(trouble: Trouble): String = when (trouble.code) {
    "parked_first" -> stringResource(R.string.issue_parked_first)
    "details_lost" -> stringResource(R.string.issue_details_lost)
    "issue_unanswered" -> stringResource(R.string.issue_unanswered)
    "not_unlocked" -> stringResource(R.string.not_unlocked)
    "no_signal" -> stringResource(R.string.issue_no_signal)
    "changed_elsewhere" -> stringResource(R.string.issue_changed)
    "confirm_details" -> stringResource(R.string.details_changed)
    else -> troubleWords(trouble)
}

/** Everything the paper will say. */
@Composable
fun WholePaper(document: Document, quote: String? = null) {
    val own = document.business
    Block(edge = MaterialTheme.colorScheme.primary) {
        Text(kindWords(document.kind), style = MaterialTheme.typography.headlineMedium)
        document.number?.let { Text(it, fontWeight = FontWeight.Bold) }
        if (document.issuedOn != null) Soft(stringResource(R.string.issued_on, dayWords(document.issuedOn)))
        when {
            document.kind == Kinds.CREDIT_NOTE -> Unit
            document.dueOn != null -> Soft(
                stringResource(if (document.kind == Kinds.QUOTE) R.string.valid_until else R.string.due_on, dayWords(document.dueOn)),
            )
            else -> Soft(
                pluralStringResource(
                    if (document.kind == Kinds.QUOTE) R.plurals.valid_days else R.plurals.due_days,
                    document.days, document.days,
                ),
            )
        }
        document.supplyOn?.let { Soft(stringResource(R.string.supply_on, dayWords(it))) }
        document.correctsNumber?.let { Text(stringResource(R.string.corrects, it)) }
        if (document.fromQuoteId != null) {
            Text(quote?.let { stringResource(R.string.from_quote, it) } ?: stringResource(R.string.from_a_quote))
        }
        if (document.reason.isNotBlank()) Text(stringResource(R.string.reason_of, document.reason))
        Part(
            stringResource(R.string.paper_from), own.tradingName, own.legalName, own.address,
            own.legalAddress.ifBlank { null }?.let { stringResource(R.string.registered_address, it) },
            own.email, own.phone,
            own.taxNumber.ifBlank { null }?.let { "${own.taxLabel} $it".trim() },
        )
        document.customer?.let {
            Part(stringResource(R.string.paper_to), it.name, it.company, it.address, it.email, it.phone)
        }
        if (document.about.isNotBlank()) Part(stringResource(R.string.about), document.about)
        for (line in document.lines) {
            HorizontalDivider()
            LineWords(line, document.currency)
        }
        HorizontalDivider()
        if (document.pricesIncludeTax) Soft(stringResource(R.string.with_tax))
        val money = { amount: Long -> Money.written(amount, document.currency) }
        if (document.taxes.isNotEmpty()) {
            Pair(stringResource(R.string.net), money(document.net))
            for (tax in document.taxes) {
                Pair(stringResource(R.string.tax_on, tax.percent, money(tax.net)), money(tax.tax))
            }
        }
        Pair(stringResource(R.string.total), money(document.total), strong = true)
        if (document.notes.isNotBlank()) Part(stringResource(R.string.document_notes), document.notes)
        if (own.paymentWords.isNotBlank()) Part(stringResource(R.string.payment_words), own.paymentWords)
        if (own.terms.isNotBlank()) Part(stringResource(R.string.terms), own.terms)
    }
}

@Composable
private fun Part(title: String, vararg texts: String?) {
    Column(verticalArrangement = Arrangement.spacedBy(Space.small / 2)) {
        Heading(title)
        texts.filterNot { it.isNullOrBlank() }.distinct().forEach { Text(it.orEmpty()) }
    }
}

/** A page of our own server, in the owner's browser. */
fun openPage(context: Context, address: String) {
    if (!address.startsWith(BuildConfig.SERVER + "/")) return
    try {
        context.startActivity(Intent(Intent.ACTION_VIEW, address.toUri()))
    } catch (_: ActivityNotFoundException) {
        // A phone without any browser could not have signed in.
    }
}

/** True when this phone cannot approve and the server named the page on which it can be done. */
fun openedPage(context: Context, problem: Problem): Boolean {
    val page = problem.page.takeIf { problem.error == "use_web_page" } ?: return false
    openPage(context, page)
    return true
}
