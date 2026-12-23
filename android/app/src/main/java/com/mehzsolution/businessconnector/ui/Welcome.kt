package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.net.SignIn
import com.mehzsolution.businessconnector.ui.theme.Space

@Composable
fun Welcome() {
    val entrance = LocalEntrance.current
    val lock = LocalServices.current.keys
    val hasLock by produceState(true) { value = lock.hasScreenLock() }
    Page(
        title = stringResource(R.string.app_name),
        bottom = {
            MainButton(stringResource(R.string.sign_in), entrance::signIn, busy = entrance.opening)
        },
    ) {
        item {
            Text(
                stringResource(R.string.welcome_title), Modifier.semantics { heading() },
                style = MaterialTheme.typography.headlineMedium,
            )
        }
        item { Text(stringResource(R.string.welcome_what), style = MaterialTheme.typography.bodyLarge) }
        item { Text(stringResource(R.string.welcome_offline), style = MaterialTheme.typography.bodyLarge) }
        item { Text(stringResource(R.string.welcome_ai), style = MaterialTheme.typography.bodyLarge) }
        if (!hasLock) item { Notice(stringResource(R.string.welcome_no_lock), Tone.WAIT) }
        item { SignInAnswer(entrance.answer) }
        item { Soft(stringResource(R.string.welcome_browser)) }
    }
}

@Composable
fun SignInAnswer(answer: SignIn.Result?) {
    val words = when (answer) {
        SignIn.Result.REFUSED -> R.string.sign_in_refused
        SignIn.Result.TRY_AGAIN -> R.string.sign_in_try_again
        SignIn.Result.NO_SIGNAL -> R.string.sign_in_no_signal
        SignIn.Result.UPDATE_NEEDED -> R.string.status_update
        SignIn.Result.DONE, null -> return
    }
    Notice(stringResource(words), Tone.BAD)
}

/** How things are, in one line under the title of every screen. The most important thing comes first. */
@Composable
fun StatusLine() {
    val services = LocalServices.current
    val entrance = LocalEntrance.current
    val sync by services.sync.status.collectAsStateWithLifecycle()
    val secrets by services.vault.secrets.collectAsStateWithLifecycle()
    val waiting by remember { services.store.waiting() }.collectAsStateWithLifecycle(emptyList())
    val known by remember { services.store.watch(com.mehzsolution.businessconnector.data.Values.BUSINESS) }
        .collectAsStateWithLifecycle(null)
    var storageLow by remember { mutableStateOf(false) }
    LifecycleResumeEffect(Unit) {
        storageLow = services.store.files.storageIsLow()
        onPauseOrDispose {}
    }
    val left = waiting.count { !it.parked }
    val leftWords = pluralStringResource(R.plurals.saved_here, left, left)
    val inside = Modifier.padding(horizontal = Space.medium, vertical = Space.small)
    when {
        sync.updateNeeded -> StateWords(stringResource(R.string.status_update), Tone.BAD, inside)
        known != null && secrets.session == null -> {
            StateWords(stringResource(R.string.status_signed_out), Tone.BAD, inside)
            SideButton(
                stringResource(R.string.sign_in), entrance::signIn, inside, enabled = !entrance.opening,
            )
            if (entrance.answer != null) SignInAnswer(entrance.answer)
        }
        storageLow -> StateWords(stringResource(R.string.status_storage), Tone.BAD, inside)
        sync.noSignal && left > 0 ->
            StateWords(stringResource(R.string.status_no_signal_saved, leftWords), Tone.WAIT, inside)
        sync.noSignal -> StateWords(stringResource(R.string.status_no_signal), Tone.WAIT, inside)
        sync.uploadsPaused -> StateWords(stringResource(R.string.status_uploads_paused), Tone.WAIT, inside)
        left > 0 && sync.working ->
            StateWords(pluralStringResource(R.plurals.sending, left, left), Tone.WAIT, inside)
        left > 0 -> StateWords(leftWords, Tone.WAIT, inside)
    }
}
