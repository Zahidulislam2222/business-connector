package com.mehzsolution.businessconnector.net

import android.net.Uri
import androidx.core.net.toUri
import com.mehzsolution.businessconnector.BuildConfig
import com.mehzsolution.businessconnector.rules.Proof
import com.mehzsolution.businessconnector.rules.Tokens
import com.mehzsolution.businessconnector.rules.base64Url
import com.mehzsolution.businessconnector.rules.sha256
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Sign-in in the system browser (RFC 8252) with PKCE. The app never sees the password. */
class SignIn(
    private val server: String,
    private val wayBack: String,
    private val deviceName: String,
    private val vault: Vault,
    private val keys: DeviceKeys,
    private val api: Api,
) {
    enum class Result { DONE, REFUSED, TRY_AGAIN, NO_SIGNAL, UPDATE_NEEDED }

    /** Makes both keys and returns the address for the browser. */
    suspend fun begin(): Uri = withContext(Dispatchers.IO) {
        keys.renew()
        val approval = keys.approvalKey()
        val step = OpenSignIn(Api.randomText(VERIFIER_SIZE), Api.randomText(STATE_SIZE), approval != null)
        vault.change { it.copy(session = null, signIn = step) }
        "$server/app/authorize".toUri().buildUpon()
            .appendQueryParameter("client_id", Api.CLIENT)
            .appendQueryParameter("response_type", "code")
            .appendQueryParameter("redirect_uri", wayBack)
            .appendQueryParameter("code_challenge", base64Url(sha256(step.verifier.encodeToByteArray())))
            .appendQueryParameter("code_challenge_method", "S256")
            .appendQueryParameter("state", step.state)
            .appendQueryParameter("dpop_jkt", Proof.thumbprint(keys.public))
            .appendQueryParameter("device_name", deviceName)
            .apply { if (approval != null) appendQueryParameter("approval_key", base64Url(approval)) }
            .build()
    }

    /** The second address is the button on the server's page, for a phone that did not open the app by itself. */
    fun isWayBack(address: Uri): Boolean = address.toString().substringBefore('?') in setOf(wayBack, BUTTON)

    /** The browser came back. An answer that does not belong to the open sign-in changes nothing. */
    suspend fun finish(address: Uri): Result {
        val step = vault.secrets.value.signIn ?: return Result.TRY_AGAIN
        if (address.getQueryParameter("state") != step.state) return Result.TRY_AGAIN
        val code = address.getQueryParameter("code")
        if (code == null) {
            vault.change { it.copy(signIn = null) }
            return if (address.getQueryParameter("error") == "access_denied") Result.REFUSED else Result.TRY_AGAIN
        }
        return try {
            val answer = api.swapCode(code, step.verifier, wayBack)
            if (!answer.ok) {
                vault.change { it.copy(signIn = null) }
                return Result.TRY_AGAIN
            }
            val tokens = answer.read<Tokens>()
            val session = Session(
                access = tokens.accessToken,
                refresh = tokens.refreshToken,
                expiresAt = System.currentTimeMillis() + tokens.expiresIn * 1000,
                deviceId = tokens.deviceId,
                approves = step.approves,
            )
            vault.change { it.copy(session = session, signIn = null) }
            Result.DONE
        } catch (_: UpdateNeeded) {
            Result.UPDATE_NEEDED
        } catch (_: IOException) {
            Result.NO_SIGNAL
        }
    }

    private companion object {
        const val BUTTON = "${BuildConfig.APPLICATION_ID}://back"
        const val VERIFIER_SIZE = 48
        const val STATE_SIZE = 16
    }
}
