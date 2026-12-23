package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Seen
import com.mehzsolution.businessconnector.data.UnsavedNote
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.CaptureState
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Money
import com.mehzsolution.businessconnector.rules.RestoreState
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.ui.theme.Space
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch

/** What the start shows: notes and drafts that are still work. */
private data class Work(
    val unsaved: List<UnsavedNote>,
    val captures: List<Seen<Capture>>,
    val drafts: List<Seen<Document>>,
    val documents: Boolean,
)

/** A phone on its side: the list needs the height more than the buttons do. */
private val LOW = 480.dp

@Composable
fun Jobs(go: Go) {
    val services = LocalServices.current
    val store = services.store
    val scope = rememberCoroutineScope()
    val work by remember {
        combine(
            store.unsavedNotes(), store.list<Capture>(Kind.CAPTURE), store.list<Document>(Kind.DOCUMENT),
        ) { unsaved, captures, documents ->
            val known = documents.associateBy { it.value.id }
            // A note whose draft is here is shown as that draft, and a finished one is among the documents.
            val open = captures.filter { it.value.state != CaptureState.DRAFTED || it.value.documentId !in known }
            Work(unsaved, open, documents.filter { it.value.state == States.DRAFT }, documents.isNotEmpty())
        }
    }.collectAsStateWithLifecycle(null)
    val profile by remember { store.profile() }.collectAsStateWithLifecycle(null)
    val sync by services.sync.status.collectAsStateWithLifecycle()

    val needsYou = needsYou()

    fun note(speak: Boolean = false, photo: Boolean = false) {
        scope.launch { go.to(At.Note(store.startNote(), speak, photo)) }
    }
    Page(
        title = stringResource(R.string.jobs), pull = true,
        below = profile?.value?.let { it.tradingName.ifBlank { it.legalName } }?.ifBlank { null },
        bottom = {
            val type: @Composable (Modifier) -> Unit = { size ->
                SideButton(
                    stringResource(R.string.type_a_note), { note() }, size, icon = { Icon(Icons.Filled.Edit, null) },
                )
                SideButton(
                    stringResource(R.string.take_a_photo), { note(photo = true) }, size,
                    icon = { Icon(painterResource(R.drawable.ic_camera), null) },
                )
            }
            val speak = @Composable { size: Modifier ->
                MainButton(
                    stringResource(R.string.speak_a_note), { note(speak = true) }, size, starts = true,
                    icon = { Icon(painterResource(R.drawable.ic_mic), null) },
                )
            }
            if (windowSize().height < LOW) {
                Row(horizontalArrangement = Arrangement.spacedBy(Space.small)) {
                    type(Modifier)
                    speak(Modifier.weight(1f))
                }
            } else {
                Buttons { type(Modifier.weight(1f)) }
                speak(Modifier)
            }
        },
    ) {
        if (needsYou != null) {
            item(key = "needs you") { NeedsYouBanner(needsYou, go) }
        }
        val own = profile?.value
        if (own != null && (own.legalName.isBlank() || own.address.isBlank())) {
            item(key = "details") {
                Notice(stringResource(R.string.jobs_add_details), Tone.WAIT) {
                    SideButton(stringResource(R.string.business_details), { go.to(At.Business) })
                }
            }
        }
        if (own != null && !own.aiAgreed) {
            item(key = "ai") {
                Block {
                    Text(stringResource(R.string.jobs_ai_offer))
                    SideButton(stringResource(R.string.jobs_ai_read), { go.to(At.Ai) })
                }
            }
        }
        val now = work
        when {
            now == null || (own == null && !sync.noSignal) -> item(key = "loading") { Loading() }
            now.unsaved.isEmpty() && now.captures.isEmpty() && now.drafts.isEmpty() ->
                item(key = "empty") { Empty(stringResource(R.string.jobs_empty)) }
            else -> {
                items(now.unsaved.size, { now.unsaved[it].id }) { UnsavedCard(now.unsaved[it], go) }
                val rows = (now.drafts + now.captures).sortedByDescending { it.change }
                items(rows.size, { rows[it].value.id }) { at ->
                    when (val value = rows[at].value) {
                        is Capture -> CaptureCard(value, go)
                        is Document -> DraftCard(value, rows[at].waiting, go)
                        else -> Unit
                    }
                }
            }
        }
    }
}

@Composable
fun NeedsYouBanner(words: String, go: Go) {
    Notice(words, Tone.BAD) {
        SideButton(stringResource(R.string.needs_you_look), { go.to(At.NeedsYou) })
    }
}

/** What waits for a decision of the owner, in words. */
@Composable
fun needsYou(): String? {
    val store = LocalServices.current.store
    val waiting by remember { store.waiting() }.collectAsStateWithLifecycle(emptyList())
    val restore by remember { store.watchAs<RestoreState>(Values.RESTORE) }.collectAsStateWithLifecycle(null)
    val lost by remember { store.lostDetails() }.collectAsStateWithLifecycle(null)
    val parked = waiting.count { it.parked } + if (lost == null) 0 else 1
    val afterRestore = restore?.needsOwner == true
    return when {
        afterRestore -> stringResource(R.string.needs_you_restore)
        parked > 0 -> pluralStringResource(R.plurals.needs_you_count, parked, parked)
        else -> null
    }
}

@Composable
private fun UnsavedCard(note: UnsavedNote, go: Go) {
    val words = note.text.lineSequence().first()
    val moment = stringResource(R.string.note_of, momentWords(note.startedAt))
    Docket(
        title = words.ifBlank { moment }, about = "", amount = null, stub = if (words.isBlank()) "" else moment,
        state = stringResource(R.string.note_unsaved), tone = Tone.WAIT, touch = { go.to(At.Note(note.id)) },
    )
}

@Composable
private fun CaptureCard(capture: Capture, go: Go) {
    val words = capture.text.ifBlank { capture.heard }.lineSequence().first()
    val moment = stringResource(R.string.note_of, momentWords(capture.recordedAt))
    val (state, tone) = captureWords(capture.state, capture.problem)
    Docket(
        title = words.ifBlank { moment }, about = "", amount = null, stub = if (words.isBlank()) "" else moment,
        state = state, tone = tone, touch = { go.to(At.Capture(capture.id)) },
    )
}

@Composable
fun DraftCard(document: Document, waiting: Boolean, go: Go) {
    val store = LocalServices.current.store
    val customer by remember(document.customerId) {
        store.one<com.mehzsolution.businessconnector.rules.Customer>(Kind.CUSTOMER, document.customerId.orEmpty())
    }.collectAsStateWithLifecycle(null)
    val name = document.customer?.name ?: customer?.value?.name
    val (state, tone) = stateWords(document)
    val heads = listOfNotNull(name, document.about.ifBlank { null }, titleOf(document)).distinct()
    Docket(
        title = heads.first(),
        about = heads.drop(1).dropLast(1).joinToString(),
        amount = Money.written(document.total, document.currency),
        stub = if (heads.size > 1) heads.last() else "",
        state = state, tone = tone,
        more = if (waiting) stringResource(R.string.saved_on_this_phone) else "",
        touch = { go.document(document) },
    )
}
