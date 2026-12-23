package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.rules.ActivityLine
import com.mehzsolution.businessconnector.rules.ActivityPage
import com.mehzsolution.businessconnector.rules.Approval
import com.mehzsolution.businessconnector.rules.ClaudeRequest
import com.mehzsolution.businessconnector.rules.ClaudeRequests
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Money
import com.mehzsolution.businessconnector.rules.Reminder
import com.mehzsolution.businessconnector.rules.RestoreState
import com.mehzsolution.businessconnector.rules.remindersOf
import com.mehzsolution.businessconnector.ui.theme.Space
import java.time.LocalDate
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch

@Composable
private fun reminders(): List<Reminder>? {
    val store = LocalServices.current.store
    return remember {
        combine(store.list<Document>(Kind.DOCUMENT), store.profile()) { documents, profile ->
            profile?.let { own -> remindersOf(documents.map { it.value }, own.value, LocalDate.now()) }
        }
    }.collectAsStateWithLifecycle(null).value
}

@Composable
fun More(go: Go) {
    val store = LocalServices.current.store
    val reminders = reminders().orEmpty().size
    val requests by remember { store.watchAs<ClaudeRequests>(Values.REQUESTS) }.collectAsStateWithLifecycle(null)
    val asked = requests?.requests.orEmpty().count { it.waiting }
    val parked by remember { store.waiting() }.collectAsStateWithLifecycle(emptyList())
    val stuck = parked.count { it.parked }
    Page(title = stringResource(R.string.more), gap = ROWS) {
        item {
            val words = if (reminders > 0) pluralStringResource(R.plurals.waiting_count, reminders, reminders) else ""
            ListRow(stringResource(R.string.reminders), words, { go.to(At.Reminders) }, 0, 3) { Count(reminders) }
        }
        item {
            val words = if (asked > 0) pluralStringResource(R.plurals.waiting_count, asked, asked) else ""
            ListRow(stringResource(R.string.requests), words, { go.to(At.Requests) }, 1, 3) { Count(asked) }
        }
        item {
            val words = if (stuck > 0) pluralStringResource(R.plurals.waiting_count, stuck, stuck) else ""
            ListRow(stringResource(R.string.needs_you), words, { go.to(At.NeedsYou) }, 2, 3) { Count(stuck) }
        }
        item { Spacer(Modifier.height(Space.medium)) }
        item { ListRow(stringResource(R.string.activity), "", { go.to(At.Activity) }, 0, 2) }
        item { ListRow(stringResource(R.string.settings), "", { go.to(At.Settings) }, 1, 2) }
    }
}

@Composable
fun RemindersScreen(go: Go) {
    val store = LocalServices.current.store
    val found = reminders()
    val restore by remember { store.watchAs<RestoreState>(Values.RESTORE) }.collectAsStateWithLifecycle(null)
    Page(
        title = stringResource(R.string.reminders), back = go::back, pull = true,
        actions = { WordButton(stringResource(R.string.reminder_days), { go.to(At.ReminderDays) }) },
    ) {
        if (restore?.checksOpen == true) item { Notice(stringResource(R.string.reminders_after_restore), Tone.WAIT) }
        when {
            found == null -> item { Loading() }
            found.isEmpty() -> item { Empty(stringResource(R.string.reminders_empty)) }
        }
        items(found.orEmpty().size, { found.orEmpty()[it].document.id }) { at ->
            val (document, late, days) = found.orEmpty()[at]
            Block {
                Heading(listOfNotNull(document.customer?.name, document.number).joinToString(": "))
                Text(Money.written(document.total, document.currency), style = MaterialTheme.typography.headlineSmall)
                val words = if (late) R.plurals.days_late else R.plurals.days_quiet
                StateMark(pluralStringResource(words, days.toInt(), days.toInt()), Tone.WAIT)
                Buttons {
                    SideButton(stringResource(R.string.write_message), { go.to(At.Message(document.id)) })
                    SideButton(stringResource(R.string.open), { go.document(document) })
                }
            }
        }
    }
}

@Composable
fun RequestsScreen(go: Go) {
    val services = LocalServices.current
    val store = services.store
    val requests by remember { store.watchAs<ClaudeRequests>(Values.REQUESTS) }.collectAsStateWithLifecycle(null)
    val doing = rememberDoing()
    LaunchedEffect(Unit) { services.courier.ask() }
    Page(title = stringResource(R.string.requests), back = go::back, pull = true) {
        item { Soft(stringResource(R.string.requests_about)) }
        doing.trouble?.let { item { Notice(troubleWords(it), Tone.BAD) } }
        val rows = requests?.requests
        when {
            rows == null -> item { Loading() }
            rows.isEmpty() -> item { Empty(stringResource(R.string.requests_empty)) }
        }
        items(rows.orEmpty().size, { rows.orEmpty()[it].id }) { RequestCard(rows.orEmpty()[it], doing) }
    }
}

@Composable
private fun RequestCard(request: ClaudeRequest, doing: Doing) {
    val services = LocalServices.current
    val approver = LocalApprover.current
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val question = stringResource(R.string.unlock_request, request.what)
    fun approve(approval: Approval) = doing.ask(
        { services.online.approve(request, approval) },
        refused = { answer -> openedPage(context, answer.problem) },
    ) { services.courier.ask() }
    Block {
        Heading(request.what)
        for (row in request.details) {
            Text(stringResource(R.string.is_now, row.firstOrNull().orEmpty(), row.getOrNull(1).orEmpty()))
        }
        StateMark(request.state, if (request.waiting) Tone.WAIT else Tone.GOOD)
        if (request.message.isNotBlank()) Soft(request.message)
        if (!request.waiting) return@Block
        Soft(stringResource(R.string.request_until, momentWords(request.expiresAt)))
        MainButton(stringResource(R.string.request_yes), busy = doing.busy, onClick = {
            scope.launch {
                when (val answer = approver.approve(question, "request", request.id, request.fingerprint)) {
                    is Approved.Yes -> approve(answer.approval)
                    Approved.Cancelled -> doing.trouble = Trouble("not_unlocked")
                    Approved.NoKey -> approve(withoutKey(request.fingerprint))
                }
            }
        })
        SideButton(stringResource(R.string.request_no), enabled = !doing.busy, onClick = {
            doing.ask({ services.online.refuse(request) }) { services.courier.ask() }
        })
    }
}

@Composable
fun ActivityScreen(go: Go) {
    val services = LocalServices.current
    val kept by remember { services.store.watchAs<ActivityPage>(Values.ACTIVITY) }.collectAsStateWithLifecycle(null)
    val doing = rememberDoing()
    var older by remember { mutableStateOf(emptyList<ActivityLine>()) }
    var next by remember { mutableStateOf<Long?>(null) }
    fun load(before: Long?) = doing.ask({ services.online.activity(before) }) { page ->
        if (before != null) older = older + page.lines
        next = page.older
    }
    LaunchedEffect(Unit) { load(null) }
    val lines = (kept?.lines.orEmpty() + older).distinctBy { it.id }
    Page(title = stringResource(R.string.activity), back = go::back, gap = ROWS) {
        doing.trouble?.let { item { Notice(troubleWords(it), Tone.WAIT) } }
        if (lines.isEmpty()) item { if (doing.busy) Loading() else Soft(stringResource(R.string.activity_empty)) }
        items(lines.size, { lines[it].id }) { at ->
            val line = lines[at]
            ListLine(line.what, stringResource(R.string.activity_line, momentWords(line.at), line.who, line.outcome), at, lines.size)
        }
        next?.let { before ->
            item { SideButton(stringResource(R.string.older_lines), { load(before) }, Modifier.padding(top = Space.medium), enabled = !doing.busy) }
        }
    }
}
