package com.mehzsolution.businessconnector.ui

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.Build
import android.os.ParcelFileDescriptor
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.CreateDocument
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.rememberVectorPainter
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.core.graphics.createBitmap
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Answer
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.rules.Can
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.Money
import com.mehzsolution.businessconnector.rules.whatCan
import com.mehzsolution.businessconnector.ui.theme.Space
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun PaperScreen(go: Go, id: String) {
    val services = LocalServices.current
    val store = services.store
    val scope = rememberCoroutineScope()
    val seen by remember { store.one<Document>(Kind.DOCUMENT, id) }.collectAsStateWithLifecycle(null)
    val made by remember {
        store.list<Document>(Kind.DOCUMENT).map { all ->
            all.map { it.value }.filter { it.fromQuoteId == id || it.correctsId == id }
        }
    }.collectAsStateWithLifecycle(emptyList())
    val profile by remember { store.profile() }.collectAsStateWithLifecycle(null)
    var crediting by rememberSaveable { mutableStateOf(false) }
    val document = seen?.value
    if (document == null) {
        Page(stringResource(R.string.document), go::back) { item { Soft(stringResource(R.string.gone)) } }
        return
    }
    val can = whatCan(document.kind, document.state)
    fun mark(word: String) {
        services.scope.launch { store.mark(document, word) }
    }
    val offer = remindersCanBeOffered()
    Page(
        title = titleOf(document), back = go::back, pull = true,
        bottom = if (Can.MESSAGE in can) {
            { MainButton(stringResource(R.string.write_message), { go.to(At.Message(id)) }) }
        } else {
            null
        },
    ) {
        item {
            val (words, tone) = stateWords(document)
            val until = if (document.kind == Kinds.QUOTE) R.string.valid_until else R.string.due_on
            val more = listOfNotNull(
                stringResource(R.string.issued_on, dayWords(document.issuedOn)),
                document.correctsNumber?.let { stringResource(R.string.corrects, it) },
                document.chasedOn?.let { stringResource(R.string.wrote_on, dayWords(it)) },
                if (document.recovered) stringResource(R.string.recovered) else null,
                if (seen?.waiting == true) stringResource(R.string.saved_on_this_phone) else null,
            )
            Docket(
                title = document.customer?.name ?: titleOf(document), about = document.about,
                amount = Money.written(document.total, document.currency),
                stub = document.dueOn?.let { stringResource(until, dayWords(it)) }.orEmpty(),
                state = words, tone = tone, more = more.joinToString("\n"),
            )
        }
        if (can.isNotEmpty() || made.isNotEmpty()) item {
            Buttons {
                if (Can.ACCEPTED in can) SideButton(stringResource(R.string.accepted), { mark("accepted") }, icon = { Icon(Icons.Filled.Check, null) })
                if (Can.DECLINED in can) SideButton(stringResource(R.string.declined), { mark("declined") })
                if (Can.PAID in can) SideButton(stringResource(R.string.paid), { mark("paid") }, icon = { Icon(Icons.Filled.Check, null) })
                for (other in made) SideButton(titleOf(other), { go.document(other) })
                if (Can.INVOICE in can && made.none { it.fromQuoteId == id }) {
                    SideButton(stringResource(R.string.make_invoice), {
                        scope.launch {
                            val days = profile?.value?.invoiceDueDays ?: 0
                            go.to(At.Draft(store.makeInvoice(document, days)))
                        }
                    })
                }
                if (Can.CREDIT in can && made.none { it.correctsId == id }) {
                    SideButton(stringResource(R.string.credit_note), { crediting = true })
                }
                if (Can.UNDO in can) WordButton(stringResource(R.string.undo), { mark("undo") })
            }
        }
        if (offer) item { RemindersOffer() }
        item { Pdf(document) }
    }
    if (crediting) {
        var reason by rememberSaveable { mutableStateOf("") }
        Question(
            stringResource(R.string.credit_note), stringResource(R.string.credit_text),
            stringResource(R.string.credit_make),
            onYes = {
                if (reason.isNotBlank()) {
                    crediting = false
                    scope.launch { go.to(At.Draft(store.makeCreditNote(document, reason.trim()))) }
                }
            },
            onNo = { crediting = false },
        ) {
            Field(stringResource(R.string.reason), reason, { reason = it }, longest = 300)
        }
    }
}

/** Before Android 13 nobody has to be asked. */
@Composable
private fun remindersCanBeOffered(): Boolean {
    val services = LocalServices.current
    val asked by remember { services.store.watch(Values.REMINDERS_ASKED) }.collectAsStateWithLifecycle("yes")
    return asked == null && !services.reminding.allowed() && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
}

/** Asked where it makes sense: after something was issued that can stay without an answer. */
@Composable
private fun RemindersOffer() {
    val services = LocalServices.current
    val permission = rememberLauncherForActivityResult(RequestPermission()) { services.reminding.setAlarm() }
    fun done() {
        services.scope.launch { services.store.put(Values.REMINDERS_ASKED, "yes") }
    }
    Block {
        Text(stringResource(R.string.reminders_offer))
        Buttons {
            SideButton(stringResource(R.string.remind_me), {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    permission.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
                done()
            })
            WordButton(stringResource(R.string.not_now), ::done)
        }
    }
}

@Composable
private fun Pdf(document: Document) {
    val services = LocalServices.current
    val context = LocalContext.current
    var tries by remember { mutableIntStateOf(0) }
    var problem by remember { mutableStateOf<String?>(null) }
    var making by remember { mutableStateOf(false) }
    val pdf = document.pdfId
    val file by produceState<File?>(null, pdf, tries) {
        if (pdf == null) return@produceState
        problem = null
        when (val answer = services.online.paper(pdf)) {
            is Answer.Done -> value = answer.value
            is Answer.No -> problem = answer.problem.error
            else -> problem = "no_signal"
        }
    }
    val pages by produceState(emptyList<ImageBitmap>(), file) {
        value = withContext(Dispatchers.IO) { file?.let(::pagesOf).orEmpty() }
    }
    val number = document.number ?: document.id
    val save = rememberLauncherForActivityResult(CreateDocument(PDF)) { target ->
        val from = file
        if (target != null && from != null) services.scope.launch { copy(context, from, target) }
    }
    LaunchedEffect(making) {
        // There is no push, so the new file is asked for a few times.
        repeat(if (making) MAKING_TRIES else 0) {
            delay(MAKING_PAUSE)
            services.courier.ask()
        }
        making = false
    }
    Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
        val ready = file
        when {
            pdf == null || making -> StateMark(stringResource(R.string.pdf_being_made), Tone.WAIT)
            problem == "file_missing" || problem == "not_found" -> {
                StateWords(stringResource(R.string.pdf_missing), Tone.BAD)
                SideButton(stringResource(R.string.pdf_again), {
                    services.scope.launch { services.online.pdfAgain(document.id) }
                    making = true
                })
            }
            problem != null -> {
                StateWords(stringResource(R.string.pdf_no_signal), Tone.WAIT)
                SideButton(stringResource(R.string.load_again), { tries++ })
            }
            ready == null -> Loading()
            else -> {
                Buttons {
                    Tile(stringResource(R.string.share_pdf), rememberVectorPainter(Icons.Filled.Share), {
                        share(context, services, ready, number, null)
                    })
                    Tile(stringResource(R.string.open_pdf), painterResource(R.drawable.ic_document), {
                        open(context, services, ready, number)
                    })
                    Tile(stringResource(R.string.save_pdf), painterResource(R.drawable.ic_save), {
                        save.launch("$number.pdf")
                    })
                }
                for ((at, page) in pages.withIndex()) {
                    Image(
                        page, stringResource(R.string.pdf_page, at + 1, pages.size), Modifier.fillMaxWidth(),
                        contentScale = ContentScale.FillWidth,
                    )
                }
            }
        }
    }
}

private const val PDF = "application/pdf"
private const val PAGE_WIDTH = 1200
private const val PAGES_SHOWN = 10
private const val MAKING_TRIES = 6
private const val MAKING_PAUSE = 5_000L

private fun pagesOf(file: File): List<ImageBitmap> = try {
    PdfRenderer(ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)).use { pdf ->
        (0 until minOf(pdf.pageCount, PAGES_SHOWN)).map { at ->
            pdf.openPage(at).use { page ->
                val picture = createBitmap(PAGE_WIDTH, PAGE_WIDTH * page.height / page.width)
                picture.eraseColor(android.graphics.Color.WHITE)
                page.render(picture, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                picture.asImageBitmap()
            }
        }
    }
} catch (_: IOException) {
    emptyList()
}

private suspend fun copy(context: Context, from: File, to: Uri) = withContext(Dispatchers.IO) {
    context.contentResolver.openOutputStream(to)?.use { out -> from.inputStream().use { it.copyTo(out) } }
}

/** A copy with the document's number as its name, readable only by the app that the owner chooses. */
private fun forOthers(services: com.mehzsolution.businessconnector.Services, file: File, number: String): Uri {
    val target = File(services.store.files.shared.apply { mkdirs() }, "$number.pdf")
    file.copyTo(target, overwrite = true)
    return services.store.files.address(target)
}

private fun open(context: Context, services: com.mehzsolution.businessconnector.Services, file: File, number: String) {
    val look = Intent(Intent.ACTION_VIEW)
        .setDataAndType(forOthers(services, file, number), PDF)
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    try {
        context.startActivity(look)
    } catch (_: ActivityNotFoundException) {
        share(context, services, file, number, null) // no app for PDFs: another way to hand it on
    }
}

/** Opens the phone's own share sheet. This app sends nothing to a customer by itself. */
fun share(
    context: Context,
    services: com.mehzsolution.businessconnector.Services,
    file: File?,
    number: String,
    text: String?,
) {
    val send = Intent(Intent.ACTION_SEND).setType(if (file == null) "text/plain" else PDF)
    if (text != null) send.putExtra(Intent.EXTRA_TEXT, text)
    if (file != null) {
        val address = forOthers(services, file, number)
        send.putExtra(Intent.EXTRA_STREAM, address).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        send.clipData = ClipData.newRawUri(number, address)
    }
    context.startActivity(Intent.createChooser(send, number))
}
