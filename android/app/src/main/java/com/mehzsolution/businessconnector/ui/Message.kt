package com.mehzsolution.businessconnector.ui

import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Answer
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Seen
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.rules.Config
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.Message
import com.mehzsolution.businessconnector.rules.MessageIn
import com.mehzsolution.businessconnector.rules.States
import java.io.File
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

@Composable
fun MessageScreen(go: Go, document: String) {
    val store = LocalServices.current.store
    val paper by remember { store.one<Document>(Kind.DOCUMENT, document) }.collectAsStateWithLifecycle(null)
    val messages by remember {
        store.list<Message>(Kind.MESSAGE).map { all -> all.filter { it.value.documentId == document } }
    }.collectAsStateWithLifecycle(null)
    var asking by rememberSaveable { mutableStateOf(false) }
    val about = paper?.value ?: return
    val latest = (messages ?: return).firstOrNull()
    if (latest == null || asking) {
        NewMessage(go, about) { asking = false }
    } else {
        ReadyMessage(go, about, latest) { asking = true }
    }
}

@Composable
private fun NewMessage(go: Go, document: Document, made: () -> Unit) {
    val services = LocalServices.current
    val config by remember { services.store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    val doing = rememberDoing()
    val quote = document.kind == Kinds.QUOTE
    val chasing = document.state == States.ISSUED && document.chasedOn != null
    var chase by rememberSaveable { mutableStateOf(chasing) }
    var byAi by rememberSaveable { mutableStateOf(false) }
    var tone by rememberSaveable { mutableStateOf("friendly") }
    // One id for this message, so that asking again after a lost answer never makes a second one.
    var id by rememberSaveable { mutableStateOf(Store.newId()) }
    val aiReady = config?.ai?.ready == true
    Page(
        title = stringResource(R.string.write_message), back = go::back,
        bottom = {
            MainButton(stringResource(R.string.make_message), busy = doing.busy, onClick = {
                val purpose = (if (chase) "chase_" else "send_") + (if (quote) "quote" else "invoice")
                val wanted = MessageIn(id, purpose, byAi && aiReady, tone)
                doing.ask({ services.online.message(document.id, wanted) }) {
                    id = Store.newId()
                    services.courier.ask()
                    made()
                }
            })
        },
    ) {
        doing.trouble?.let { item { Notice(messageTrouble(it), Tone.BAD) } }
        item {
            Block {
                Heading(titleOf(document))
                Option(
                    stringResource(if (quote) R.string.message_send_quote else R.string.message_send_invoice),
                    !chase, { chase = false },
                )
                if (document.state == States.ISSUED) {
                    Option(
                        stringResource(if (quote) R.string.message_chase_quote else R.string.message_chase_invoice),
                        chase, { chase = true },
                    )
                }
            }
        }
        item {
            Block {
                Heading(stringResource(R.string.message_who_writes))
                Option(stringResource(R.string.message_template), !byAi, { byAi = false })
                if (aiReady) {
                    Option(stringResource(R.string.message_ai, config?.ai?.writingCompany.orEmpty()), byAi, { byAi = true })
                } else {
                    Soft(aiWords(config?.ai?.whyNot ?: "ai_off"))
                }
                if (byAi && aiReady) {
                    Heading(stringResource(R.string.tone))
                    Option(stringResource(R.string.tone_friendly), tone == "friendly", { tone = "friendly" })
                    Option(stringResource(R.string.tone_formal), tone == "formal", { tone = "formal" })
                    Option(stringResource(R.string.tone_firm), tone == "firm", { tone = "firm" })
                }
            }
        }
        item { Soft(stringResource(R.string.message_nothing_sent)) }
    }
}

@Composable
private fun messageTrouble(trouble: Trouble) =
    if (trouble.code == "no_signal") stringResource(R.string.message_no_signal) else troubleWords(trouble)

@Composable
private fun ReadyMessage(go: Go, document: Document, seen: Seen<Message>, another: () -> Unit) {
    val services = LocalServices.current
    val store = services.store
    val context = LocalContext.current
    val message = seen.value
    val writing = message.state == "writing"
    val file by produceState<File?>(null, document.pdfId) {
        value = document.pdfId?.let { (services.online.paper(it) as? Answer.Done)?.value }
    }
    var text by rememberSaveable(message.id, message.text) { mutableStateOf(message.text) }
    LaunchedEffect(message.id, message.text) {
        store.value(Values.message(message.id))?.let { text = it }
        snapshotFlow { text }.drop(1).collect { store.put(Values.message(message.id), it) }
    }
    Page(
        title = stringResource(R.string.message), back = go::back,
        bottom = if (writing) {
            null
        } else {
            {
                if (message.state != "shared") {
                    SideButton(stringResource(R.string.i_sent_it), {
                        services.scope.launch { store.messageShared(message) }
                        go.back()
                    })
                }
                MainButton(stringResource(R.string.share_message), {
                    share(context, services, file, document.number.orEmpty(), text)
                })
            }
        },
    ) {
        if (writing) {
            item { Notice(stringResource(R.string.message_writing), Tone.WAIT) }
            item { Loading() }
            return@Page
        }
        if (message.madeBy == "ai") item { Notice(stringResource(R.string.message_by_ai), Tone.WAIT) }
        if (message.state == "shared") item { StateWords(stringResource(R.string.message_shared), Tone.GOOD) }
        item { Field(stringResource(R.string.message), text, { text = it }, longest = 4000, lines = 6) }
        item {
            Soft(stringResource(if (file != null) R.string.message_with_pdf else R.string.message_without_pdf))
        }
        item { Text(stringResource(R.string.message_nothing_sent)) }
        item { WordButton(stringResource(R.string.message_another), another) }
    }
}
