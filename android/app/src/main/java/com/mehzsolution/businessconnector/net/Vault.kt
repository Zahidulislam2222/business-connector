package com.mehzsolution.businessconnector.net

import android.content.Context
import android.util.AtomicFile
import com.mehzsolution.businessconnector.rules.wire
import java.io.File
import java.io.IOException
import java.security.GeneralSecurityException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException

@Serializable
data class Session(
    val access: String,
    val refresh: String,
    val expiresAt: Long,
    val deviceId: String,
    val approves: Boolean,
    /** The business behind this sign-in was compared with the copy on this phone. Until then nothing is sent. */
    val checked: Boolean = false,
)

/** A sign-in that is open in the browser. It is kept, because Android may close the app meanwhile. */
@Serializable
data class OpenSignIn(val verifier: String, val state: String, val approves: Boolean)

@Serializable
data class Secrets(
    val session: Session? = null,
    val signIn: OpenSignIn? = null,
    /** Seconds to add to this phone's clock to get the server's. */
    val clock: Long = 0,
)

interface SecretsFile {
    fun read(): Secrets

    fun write(secrets: Secrets)
}

class Vault(private val file: SecretsFile) {
    private val state = MutableStateFlow(file.read())
    val secrets: StateFlow<Secrets> = state.asStateFlow()
    val session: Session? get() = state.value.session

    @Synchronized
    fun change(how: (Secrets) -> Secrets) {
        val next = how(state.value)
        if (next == state.value) return
        file.write(next)
        state.value = next
    }
}

/** Encrypted with a key of the Android Keystore, in a folder that no backup and no transfer to a new phone takes. */
class KeystoreSecretsFile(context: Context) : SecretsFile {
    private val file = AtomicFile(File(context.noBackupFilesDir, "secrets"))

    override fun read(): Secrets = try {
        val bytes = file.readFully()
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(TAG_BITS, bytes, 0, IV_SIZE))
        wire.decodeFromString(cipher.doFinal(bytes, IV_SIZE, bytes.size - IV_SIZE).decodeToString())
    } catch (_: IOException) {
        Secrets() // the first start
    } catch (_: GeneralSecurityException) {
        Secrets() // the phone lost its key: sign in again, the copy and the unsent work are elsewhere
    } catch (_: SerializationException) {
        Secrets()
    }

    override fun write(secrets: Secrets) {
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val sealed = cipher.iv + cipher.doFinal(wire.encodeToString(secrets).encodeToByteArray())
        val out = file.startWrite()
        try {
            out.write(sealed)
            file.finishWrite(out)
        } catch (problem: IOException) {
            file.failWrite(out)
            throw problem
        }
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance("AES", KEYSTORE).run {
            init(secretsKeySpec(ALIAS))
            generateKey()
        }
    }

    private companion object {
        const val ALIAS = "secrets"
        const val CIPHER = "AES/GCM/NoPadding"
        const val IV_SIZE = 12
        const val TAG_BITS = 128
    }
}
