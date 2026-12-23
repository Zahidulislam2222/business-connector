package com.mehzsolution.businessconnector

import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.browser.auth.AuthTabIntent
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.net.toUri
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.mehzsolution.businessconnector.net.SignIn
import com.mehzsolution.businessconnector.remind.Reminding
import com.mehzsolution.businessconnector.ui.AppScreens
import com.mehzsolution.businessconnector.ui.Entrance
import com.mehzsolution.businessconnector.ui.LocalApprover
import com.mehzsolution.businessconnector.ui.LocalEntrance
import com.mehzsolution.businessconnector.ui.LocalServices
import com.mehzsolution.businessconnector.ui.Unlock
import com.mehzsolution.businessconnector.ui.theme.AppTheme
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity(), Entrance {
    private val services get() = (application as App).services
    private lateinit var unlock: Unlock

    override var answer by mutableStateOf<SignIn.Result?>(null)
    override var opening by mutableStateOf(false)
        private set
    private var openReminders by mutableStateOf(false)

    /** Chrome gives the way back here. Another browser opens the app by its address, see onNewIntent. */
    private val browser = AuthTabIntent.registerActivityResultLauncher(this) { result ->
        result.resultUri?.let(::cameBack)
        if (result.resultCode in NOT_VERIFIED) answer = SignIn.Result.TRY_AGAIN
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The band behind the clock is dark by day and by night.
        enableEdgeToEdge(statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT))
        unlock = Unlock(this, services.keys, getString(R.string.unlock_title))
        if (savedInstanceState == null) look(intent)
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                services.photos.pickUp(services.scope)
                services.courier.whileOpen()
            }
        }
        setContent {
            CompositionLocalProvider(
                LocalServices provides services,
                LocalApprover provides unlock,
                LocalEntrance provides this,
            ) {
                AppTheme { AppScreens(openReminders, remindersOpened = { openReminders = false }) }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        look(intent)
    }

    /** Recording goes on only while the app is on screen, but turning the phone does not end it. */
    override fun onStop() {
        if (!isChangingConfigurations) services.recorder.stop()
        super.onStop()
    }

    private fun look(intent: Intent) {
        intent.data?.let(::cameBack)
        if (intent.action == Reminding.ACTION) openReminders = true
    }

    override fun signIn() {
        if (opening) return
        opening = true
        answer = null
        lifecycleScope.launch {
            services.account.beforeSignIn()
            val address = services.signIn.begin()
            val tab = AuthTabIntent.Builder().build()
            val back = BuildConfig.WAY_BACK.toUri()
            try {
                if (back.scheme == "https") {
                    tab.launch(browser, address, checkNotNull(back.host), checkNotNull(back.path))
                } else {
                    tab.launch(browser, address, checkNotNull(back.scheme))
                }
            } catch (_: android.content.ActivityNotFoundException) {
                answer = SignIn.Result.TRY_AGAIN
            }
            opening = false
        }
    }

    private fun cameBack(address: Uri) {
        if (!services.signIn.isWayBack(address)) return
        services.scope.launch {
            val result = services.signIn.finish(address)
            lifecycleScope.launch { answer = result }
            if (result == SignIn.Result.DONE) {
                services.courier.ask()
            }
        }
    }

    private companion object {
        /** Chrome could not check with our server that the address belongs to this app. */
        val NOT_VERIFIED = setOf(AuthTabIntent.RESULT_VERIFICATION_FAILED, AuthTabIntent.RESULT_VERIFICATION_TIMED_OUT)
    }
}
