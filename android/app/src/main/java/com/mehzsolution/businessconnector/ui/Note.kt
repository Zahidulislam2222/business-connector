package com.mehzsolution.businessconnector.ui

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.media.MediaPlayer
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts.PickMultipleVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.activity.result.contract.ActivityResultContracts.TakePicture
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.withResumed
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Answer
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.data.UnsavedNote
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.media.Photos
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.CaptureState
import com.mehzsolution.businessconnector.rules.Config
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.ui.theme.Space
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** What is allowed for one note until the server said its own limits once. */
private object Usual {
    const val VOICE_SECONDS = 300
    const val VOICE_BYTES = 8_000_000L
    const val PHOTOS = 6
}

private const val NOTE_LONGEST = 8000

@Composable
fun NoteScreen(go: Go, id: String, speak: Boolean, photo: Boolean = false) {
    val services = LocalServices.current
    val store = services.store
    val note by remember { store.unsavedNote(id) }.collectAsStateWithLifecycle(null)
    val profile by remember { store.profile() }.collectAsStateWithLifecycle(null)
    val recording by services.recorder.recording.collectAsStateWithLifecycle()
    var wantsDraft by rememberSaveable { mutableStateOf(true) }
    var saving by remember { mutableStateOf(false) }
    var removing by remember { mutableStateOf(false) }
    var here by rememberSaveable { mutableStateOf(false) }
    var leaving by remember { mutableStateOf(false) }
    val now = note
    if (now == null) {
        // Saved, also when the phone was turned meanwhile.
        val owner = LocalLifecycleOwner.current
        if (here && !leaving) LaunchedEffect(Unit) { owner.lifecycle.withResumed { go.back() } }
        return
    }
    LaunchedEffect(Unit) { here = true }
    val aiOn = profile?.value?.aiOn == true
    var text by rememberSaveable { mutableStateOf(now.text) }

    // Every letter is on the disk before the next one.
    LaunchedEffect(Unit) {
        snapshotFlow { text }.drop(1).collect { typed -> store.changeNote(id) { it.copy(text = typed) } }
    }
    DisposableEffect(Unit) {
        onDispose { services.scope.launch { store.changeNote(id) { it.copy(text = text) } } }
    }
    fun leave() {
        leaving = true
        services.recorder.stop()
        services.scope.launch {
            services.photos.finish()
            if (!services.recorder.finish(id)) return@launch
            val left = store.db.notes().find(id)
            if (left != null && text.isBlank() && left.voiceId == null && left.photoIds.isEmpty()) store.dropNote(id)
        }
        go.back()
    }
    BackHandler(onBack = ::leave)
    val something = text.isNotBlank() || now.voiceId != null || now.photoIds.isNotEmpty() || recording != null
    Page(
        title = stringResource(R.string.new_note),
        back = ::leave,
        actions = { WordButton(stringResource(R.string.delete), { removing = true }, bad = true) },
        bottom = {
            if (aiOn) Tick(stringResource(R.string.note_wants_draft), wantsDraft, { wantsDraft = it })
            MainButton(
                stringResource(R.string.save_note), busy = saving, enabled = something,
                onClick = {
                    saving = true
                    services.recorder.stop()
                    services.scope.launch {
                        services.photos.finish()
                        // A recording that could not be put into the note stays on the screen, and so does the note.
                        if (services.recorder.finish(id)) {
                            store.changeNote(id) { it.copy(text = text) }
                            store.saveNote(id, wantsDraft = aiOn && wantsDraft)
                        }
                        saving = false
                    }
                },
            )
        },
    ) {
        item { Voice(now, recording?.takeIf { it.note == id }, speak) }
        item {
            Field(
                stringResource(R.string.note_text), text, { text = it }, longest = NOTE_LONGEST, lines = 4,
            )
        }
        item { NotePhotos(now, photo) }
        item {
            CustomerChoice(now.customerId) { chosen ->
                services.scope.launch { store.changeNote(id) { it.copy(customerId = chosen) } }
            }
        }
        item { Soft(stringResource(R.string.note_kept_here)) }
    }
    if (removing) {
        Question(
            stringResource(R.string.note_delete_title), stringResource(R.string.note_delete_text),
            stringResource(R.string.delete),
            onYes = {
                leaving = true
                services.recorder.stop()
                services.scope.launch {
                    services.photos.finish()
                    services.recorder.finish(id)
                    store.dropNote(id)
                }
                go.back()
            },
            onNo = { removing = false }, bad = true,
        )
    }
}

private fun clock(seconds: Int) = "${seconds / 60}:${(seconds % 60).toString().padStart(2, '0')}"

@Composable
private fun Voice(note: UnsavedNote, recording: com.mehzsolution.businessconnector.media.Recording?, speak: Boolean) {
    val services = LocalServices.current
    val context = LocalContext.current
    val config by remember { services.store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    val longest = config?.voiceMaxSeconds ?: Usual.VOICE_SECONDS
    var allowed by remember {
        val state = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO)
        mutableStateOf(state == PackageManager.PERMISSION_GRANTED)
    }
    var refused by rememberSaveable { mutableStateOf(false) }
    var begun by rememberSaveable { mutableStateOf(!speak) }
    var broken by remember { mutableStateOf(false) }
    var again by remember { mutableStateOf(false) }

    fun start() {
        broken = !services.recorder.start(note.id, longest, config?.voiceMaxBytes ?: Usual.VOICE_BYTES)
    }
    val ask = rememberLauncherForActivityResult(RequestPermission()) { yes ->
        allowed = yes
        refused = !yes
        if (yes) start()
    }
    LaunchedEffect(Unit) {
        if (!begun && allowed && note.voiceId == null) start()
        begun = true
    }
    if (recording != null) {
        val view = LocalView.current
        DisposableEffect(view) {
            view.keepScreenOn = true
            onDispose { view.keepScreenOn = false }
        }
        Block(edge = MaterialTheme.colorScheme.primary) {
            StateWords(stringResource(R.string.recording), Tone.BAD)
            Text(
                stringResource(R.string.recording_time, clock(recording.seconds), clock(longest)),
                style = MaterialTheme.typography.headlineMedium,
            )
            val level = stringResource(R.string.recording_level)
            LinearProgressIndicator(
                progress = { recording.level },
                Modifier.fillMaxWidth().semantics { contentDescription = level },
            )
            MainButton(
                stringResource(R.string.stop), services.recorder::stop,
                icon = { Icon(painterResource(R.drawable.ic_stop), null) },
            )
        }
        return
    }
    val unfinished by services.recorder.unfinished.collectAsStateWithLifecycle()
    val working = unfinished[note.id]
    if (working != null) {
        Block {
            if (working) {
                Soft(stringResource(R.string.recording_saving))
            } else {
                StateWords(stringResource(R.string.recording_waits), Tone.BAD)
                SideButton(stringResource(R.string.try_again), {
                    services.scope.launch { services.recorder.finish(note.id) }
                })
            }
        }
        return
    }
    Block {
        val voice = note.voiceId
        when {
            voice != null -> {
                StateWords(stringResource(R.string.recorded), Tone.GOOD)
                Buttons {
                    Play(voice)
                    SideButton(stringResource(R.string.record_again), { again = true })
                }
            }
            allowed -> SideButton(
                stringResource(R.string.speak_a_note), ::start,
                icon = { Icon(painterResource(R.drawable.ic_mic), null) },
            )
            else -> {
                Text(stringResource(R.string.microphone_why))
                if (refused) {
                    StateWords(stringResource(R.string.microphone_refused), Tone.WAIT)
                    SideButton(stringResource(R.string.open_settings), {
                        val page = Uri.fromParts("package", context.packageName, null)
                        context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, page))
                    })
                }
                SideButton(
                    stringResource(R.string.microphone_allow), { ask.launch(Manifest.permission.RECORD_AUDIO) },
                    icon = { Icon(painterResource(R.drawable.ic_mic), null) },
                )
            }
        }
        if (broken) StateWords(stringResource(R.string.microphone_broken), Tone.BAD)
    }
    if (again) {
        Question(
            stringResource(R.string.record_again), stringResource(R.string.record_again_text),
            stringResource(R.string.record_again),
            onYes = {
                again = false
                val old = note.voiceId
                services.scope.launch {
                    services.store.changeNote(note.id) { it.copy(voiceId = null) }
                    old?.let { services.store.dropFile(it) }
                }
                start()
            },
            onNo = { again = false },
        )
    }
}

@Composable
private fun Play(voice: String) {
    val store = LocalServices.current.store
    var player by remember { mutableStateOf<MediaPlayer?>(null) }
    fun stop() {
        player?.release()
        player = null
    }
    DisposableEffect(voice) { onDispose(::stop) }
    if (player != null) {
        SideButton(
            stringResource(R.string.stop), ::stop, icon = { Icon(painterResource(R.drawable.ic_stop), null) },
        )
        return
    }
    SideButton(
        stringResource(R.string.listen), icon = { Icon(Icons.Filled.PlayArrow, null) },
        onClick = {
            val new = MediaPlayer()
            try {
                new.setDataSource(store.files.note("$voice.m4a").path)
                new.setOnCompletionListener { stop() }
                new.prepare()
                new.start()
                player = new
            } catch (_: IOException) {
                new.release()
            }
        },
    )
}

@Composable
private fun NotePhotos(note: UnsavedNote, first: Boolean) {
    val services = LocalServices.current
    val context = LocalContext.current
    val scope = services.scope
    val config by remember { services.store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    val most = config?.photosPerNote ?: Usual.PHOTOS
    val largest = config?.photoMaxBytes ?: Photos.USUAL_BYTES
    var problem by rememberSaveable { mutableStateOf<Int?>(null) }
    val room = most - note.photoIds.size

    // The name outlives this app: Android may stop it while the camera is open.
    var taking by rememberSaveable { mutableStateOf("") }
    val camera = rememberLauncherForActivityResult(TakePicture()) { taken ->
        val file = File(services.store.files.camera, taking)
        when {
            taking.isEmpty() -> Unit
            !taken -> file.delete()
            else -> services.photos.begin(scope) {
                if (!services.photos.taken(file, largest)) problem = R.string.photo_broken
            }
        }
        taking = ""
    }
    val picker = rememberLauncherForActivityResult(PickMultipleVisualMedia(maxOf(most, 2))) { chosen ->
        services.photos.begin(scope) {
            problem = if (chosen.size > room) R.string.photo_too_many else null
            for (photo in chosen.take(room)) {
                if (!services.photos.add(note.id, photo, largest)) problem = R.string.photo_broken
            }
        }
    }
    fun take() {
        try {
            val file = services.photos.forCamera(note.id)
            taking = file.name
            camera.launch(services.store.files.address(file))
        } catch (_: ActivityNotFoundException) {
            problem = R.string.no_camera
        }
    }
    var begun by rememberSaveable { mutableStateOf(!first) }
    LaunchedEffect(Unit) {
        if (!begun) take()
        begun = true
    }
    val adding by services.photos.busy.collectAsStateWithLifecycle()
    Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
        Heading(stringResource(R.string.photos))
        if (adding > 0) Soft(stringResource(R.string.photo_adding))
        Buttons {
            for ((at, photo) in note.photoIds.withIndex()) {
                Column {
                    Photo(photo, stringResource(R.string.photo_number, at + 1))
                    WordButton(stringResource(R.string.remove), bad = true, onClick = {
                        scope.launch {
                            services.store.changeNote(note.id) { it.copy(photoIds = it.photoIds - photo) }
                            services.store.dropFile(photo)
                        }
                    })
                }
            }
        }
        Buttons {
            SideButton(
                stringResource(R.string.take_a_photo), enabled = room > 0,
                icon = { Icon(painterResource(R.drawable.ic_camera), null) }, onClick = ::take,
            )
            SideButton(
                stringResource(R.string.choose_photos), enabled = room > 0,
                icon = { Icon(painterResource(R.drawable.ic_gallery), null) },
                onClick = { picker.launch(PickVisualMediaRequest(PickVisualMedia.ImageOnly)) },
            )
        }
        problem?.let { StateWords(stringResource(it, most), Tone.BAD) }
    }
}

/** A small picture of a photo that is here or, for an old note, on the server. */
@Composable
fun Photo(id: String, words: String) {
    val services = LocalServices.current
    val picture by produceState<ImageBitmap?>(null, id) {
        val file = (services.online.photo(id) as? Answer.Done)?.value
        value = withContext(Dispatchers.IO) { file?.let(::small) }
    }
    val shown = picture
    if (shown == null) {
        Soft(words)
    } else {
        Image(
            shown, words, Modifier.size(96.dp).clip(MaterialTheme.shapes.small), contentScale = ContentScale.Crop,
        )
    }
}

private fun small(file: File): ImageBitmap? {
    val how = android.graphics.BitmapFactory.Options().apply { inSampleSize = 4 }
    return android.graphics.BitmapFactory.decodeFile(file.path, how)?.asImageBitmap()
}

/** A note that was saved: where it is, what was heard, and what can be done. */
@Composable
fun CaptureScreen(go: Go, id: String) {
    val services = LocalServices.current
    val store = services.store
    val scope = rememberCoroutineScope()
    val seen by remember { store.one<Capture>(Kind.CAPTURE, id) }.collectAsStateWithLifecycle(null)
    val draft by remember(seen?.value?.documentId) {
        store.one<Document>(Kind.DOCUMENT, seen?.value?.documentId.orEmpty())
    }.collectAsStateWithLifecycle(null)
    val profile by remember { store.profile() }.collectAsStateWithLifecycle(null)
    val config by remember { store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    var removing by remember { mutableStateOf(false) }
    val capture = seen?.value
    val customer by remember(capture?.customerId) {
        store.one<Customer>(Kind.CUSTOMER, capture?.customerId.orEmpty())
    }.collectAsStateWithLifecycle(null)
    Page(
        title = stringResource(R.string.note), back = go::back,
        actions = { WordButton(stringResource(R.string.delete), { removing = true }, bad = true) },
    ) {
        if (capture == null) {
            item { Soft(stringResource(R.string.gone)) }
            return@Page
        }
        item {
            Block {
                val (state, tone) = captureWords(capture.state, capture.problem)
                StateWords(if (capture.state == CaptureState.DRAFTED) stringResource(R.string.note_drafted) else state, tone)
                Soft(momentWords(capture.recordedAt))
                customer?.value?.let { Text(it.name) }
                val made = draft?.value
                when {
                    made != null -> SideButton(titleOf(made), { go.document(made) })
                    capture.state == CaptureState.WORKING ->
                        SideButton(stringResource(R.string.stop), {
                            services.scope.launch { store.captureCommand(capture, "stop") }
                        })
                }
            }
        }
        val missing = capture.missingFiles.filter { capture.state == CaptureState.UPLOADING && seen?.waiting == false }
        if (missing.isNotEmpty()) item { MissingFiles(missing) }
        if (capture.text.isNotBlank()) {
            item {
                Heading(stringResource(R.string.note_text))
                Text(capture.text)
            }
        }
        if (capture.heard.isNotBlank()) {
            item {
                Heading(stringResource(R.string.heard))
                Text(capture.heard)
            }
        }
        if (capture.photoIds.isNotEmpty()) {
            item {
                Buttons {
                    for ((at, photo) in capture.photoIds.withIndex()) {
                        Photo(photo, stringResource(R.string.photo_number, at + 1))
                    }
                }
            }
        }
        if (draft == null && capture.state != CaptureState.WORKING) {
            val words = capture.text.isNotBlank() || capture.voiceId != null
            val rests = capture.state in setOf(CaptureState.PAUSED, CaptureState.FAILED, CaptureState.KEPT)
            item {
                Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
                    if (rests && words && profile?.value?.aiOn == true) {
                        if (config?.ai?.ready == false) Soft(aiWords(config?.ai?.whyNot.orEmpty()))
                        SideButton(stringResource(R.string.try_ai), {
                            services.scope.launch { store.captureCommand(capture, "again") }
                        })
                    }
                    SideButton(stringResource(R.string.write_by_hand), {
                        scope.launch {
                            val own = profile?.value
                            val quote = Document(
                                id = Store.newId(),
                                customerId = capture.customerId,
                                captureId = capture.id,
                                days = own?.quoteValidDays ?: Document("").days,
                                currency = own?.currency ?: "GBP",
                                pricesIncludeTax = own?.pricesIncludeTax == true,
                            )
                            store.save(quote)
                            go.instead(At.Draft(quote.id))
                        }
                    })
                }
            }
        }
    }
    if (removing) {
        Question(
            stringResource(R.string.note_delete_title), stringResource(R.string.note_delete_text),
            stringResource(R.string.delete),
            onYes = {
                services.scope.launch { store.remove(Kind.CAPTURE, id) }
                go.back()
            },
            onNo = { removing = false }, bad = true,
        )
    }
}

@Composable
private fun MissingFiles(missing: List<String>) {
    val store = LocalServices.current.store
    val gone by produceState(0, missing) { value = missing.count { store.file(it) == null } }
    if (gone > 0) Notice(stringResource(R.string.note_file_missing), Tone.BAD)
}
