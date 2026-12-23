package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.net.SignIn
import com.mehzsolution.businessconnector.ui.theme.LocalLivery
import com.mehzsolution.businessconnector.ui.theme.Space

@Composable
fun Welcome() {
    val entrance = LocalEntrance.current
    val lock = LocalServices.current.keys
    val hasLock by produceState(true) { value = lock.hasScreenLock() }
    Page(
        title = stringResource(R.string.app_name),
        bottom = {
            MainButton(stringResource(R.string.sign_in), entrance::signIn, busy = entrance.opening, starts = true)
        },
    ) {
        item {
            Text(
                stringResource(R.string.welcome_title), Modifier.semantics { heading() },
                style = MaterialTheme.typography.headlineLarge,
            )
        }
        item { Example() }
        item { Text(stringResource(R.string.welcome_what), style = MaterialTheme.typography.bodyLarge) }
        item { Text(stringResource(R.string.welcome_offline), style = MaterialTheme.typography.bodyLarge) }
        item { Text(stringResource(R.string.welcome_ai), style = MaterialTheme.typography.bodyLarge) }
        if (!hasLock) item { Notice(stringResource(R.string.welcome_no_lock), Tone.WAIT) }
        item { SignInAnswer(entrance.answer) }
        item { Soft(stringResource(R.string.welcome_browser)) }
    }
}

/** What the app does, shown once: words said on site, and the quote they became. */
@Composable
private fun Example() {
    val words = stringResource(R.string.welcome_example)
    Column(
        Modifier.semantics(mergeDescendants = true) { contentDescription = words },
        verticalArrangement = Arrangement.spacedBy(Space.small),
    ) {
        Column(Modifier.clearAndSetSemantics {}, verticalArrangement = Arrangement.spacedBy(Space.small)) {
            Row(
                Modifier.background(LocalLivery.current.mast, RoundedCornerShape(Space.docketRadius))
                    .padding(horizontal = Space.medium, vertical = Space.medium * 3 / 4),
                horizontalArrangement = Arrangement.spacedBy(Space.small),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(painterResource(R.drawable.ic_mic), null, tint = LocalLivery.current.signal)
                Text(stringResource(R.string.welcome_example_said), color = LocalLivery.current.onMast)
            }
            Docket(
                title = stringResource(R.string.welcome_example_customer),
                about = stringResource(R.string.welcome_example_about),
                amount = stringResource(R.string.welcome_example_total),
                stub = stringResource(R.string.welcome_example_kind),
                state = stringResource(R.string.state_accepted), tone = Tone.GOOD,
            )
        }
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
    when {
        sync.updateNeeded -> Strip(stringResource(R.string.status_update), Tone.BAD)
        known != null && secrets.session == null -> {
            Strip(stringResource(R.string.status_signed_out), Tone.BAD) {
                SideButton(stringResource(R.string.sign_in), entrance::signIn, enabled = !entrance.opening)
                if (entrance.answer != null) SignInAnswer(entrance.answer)
            }
        }
        storageLow -> Strip(stringResource(R.string.status_storage), Tone.BAD)
        sync.noSignal && left > 0 -> Strip(stringResource(R.string.status_no_signal_saved, leftWords), Tone.WAIT)
        sync.noSignal -> Strip(stringResource(R.string.status_no_signal), Tone.WAIT)
        sync.uploadsPaused -> Strip(stringResource(R.string.status_uploads_paused), Tone.WAIT)
        left > 0 && sync.working -> Strip(pluralStringResource(R.plurals.sending, left, left), Tone.WAIT)
        left > 0 -> Strip(leftWords, Tone.WAIT)
    }
}
