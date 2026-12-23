package com.mehzsolution.businessconnector.ui

import android.app.Activity
import android.app.KeyguardManager
import android.hardware.biometrics.BiometricManager.Authenticators
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts.StartActivityForResult
import androidx.annotation.RequiresApi
import androidx.compose.runtime.staticCompositionLocalOf
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.net.DeviceKeys
import com.mehzsolution.businessconnector.rules.Approval
import com.mehzsolution.businessconnector.rules.approvalText
import com.mehzsolution.businessconnector.rules.base64Url
import java.security.GeneralSecurityException
import java.security.Signature
import kotlin.coroutines.resume
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

sealed interface Approved {
    data class Yes(val approval: Approval) : Approved

    data object Cancelled : Approved

    /** This phone cannot approve: no screen lock at the sign-in, or it was removed since. */
    data object NoKey : Approved
}

/** Asks for the unlock and signs exactly one thing that was on the screen. */
interface Approver {
    /** `words` say in the question of Android what is approved. */
    suspend fun approve(words: String, command: String, target: String, fingerprint: String): Approved
}

val LocalApprover = staticCompositionLocalOf<Approver> { error("only the activity can ask for the unlock") }

class Unlock(private val activity: ComponentActivity, private val keys: DeviceKeys, private val title: String) :
    Approver {
    private var confirming: CompletableDeferred<Boolean>? = null
    private val screenLock = activity.registerForActivityResult(StartActivityForResult()) {
        confirming?.complete(it.resultCode == Activity.RESULT_OK)
    }

    override suspend fun approve(words: String, command: String, target: String, fingerprint: String): Approved {
        val signature = withContext(Dispatchers.Default) { keys.approval() } ?: return Approved.NoKey
        val key = Store.newId() // one for this tap; every repeat of the request carries the same one
        val open = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) prompt(words, signature) else lock(words)
        if (!open) return Approved.Cancelled
        return try {
            withContext(Dispatchers.Default) {
                keys.afterUnlock(signature)
                signature.update(approvalText(command, target, fingerprint, key).encodeToByteArray())
                Approved.Yes(Approval(fingerprint, key, base64Url(signature.sign())))
            }
        } catch (_: GeneralSecurityException) {
            Approved.NoKey
        }
    }

    @RequiresApi(Build.VERSION_CODES.R)
    private suspend fun prompt(words: String, signature: Signature): Boolean = suspendCancellableCoroutine { go ->
        val stop = CancellationSignal()
        go.invokeOnCancellation { stop.cancel() }
        val answer = object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                if (go.isActive) go.resume(true)
            }

            override fun onAuthenticationError(code: Int, words: CharSequence) {
                if (go.isActive) go.resume(false)
            }
        }
        BiometricPrompt.Builder(activity)
            .setTitle(title)
            .setDescription(words)
            .setAllowedAuthenticators(Authenticators.BIOMETRIC_STRONG or Authenticators.DEVICE_CREDENTIAL)
            .build()
            .authenticate(BiometricPrompt.CryptoObject(signature), stop, activity.mainExecutor, answer)
    }

    /** Before Android 11: the screen lock opens the key for a few seconds. */
    @Suppress("DEPRECATION")
    private suspend fun lock(words: String): Boolean {
        val question = activity.getSystemService(KeyguardManager::class.java)
            .createConfirmDeviceCredentialIntent(title, words) ?: return false
        return CompletableDeferred<Boolean>().also {
            confirming = it
            screenLock.launch(question)
        }.await()
    }
}

/** Sent when this phone has no approval key. It approves nothing: the server answers with the page to do it on. */
fun withoutKey(fingerprint: String) = Approval(fingerprint, "00000000-0000-4000-8000-000000000000", "")
