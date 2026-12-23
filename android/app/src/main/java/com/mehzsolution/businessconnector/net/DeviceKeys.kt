package com.mehzsolution.businessconnector.net

import android.app.KeyguardManager
import android.content.Context
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec

internal const val KEYSTORE = "AndroidKeyStore"

internal fun secretsKeySpec(alias: String) =
    KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
        .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
        .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
        .setKeySize(AES_BITS)
        .build()

private const val AES_BITS = 256

/** The key that signs every request. It cannot leave the phone and needs no unlock. */
interface RequestKey {
    val public: ECPublicKey

    /** ECDSA with SHA-256, as DER. */
    fun sign(text: ByteArray): ByteArray
}

/** Both keys of this phone. They are made new for each sign-in. */
class DeviceKeys(private val context: Context) : RequestKey {
    private val store get() = KeyStore.getInstance(KEYSTORE).apply { load(null) }

    override val public: ECPublicKey get() = store.getCertificate(REQUEST).publicKey as ECPublicKey

    override fun sign(text: ByteArray): ByteArray = Signature.getInstance(ECDSA).run {
        initSign(store.getKey(REQUEST, null) as PrivateKey)
        update(text)
        sign()
    }

    fun renew() {
        make(REQUEST) {}
        store.deleteEntry(APPROVAL)
        if (hasScreenLock()) make(APPROVAL, ::onlyAfterUnlock)
    }

    fun forget() {
        store.deleteEntry(REQUEST)
        store.deleteEntry(APPROVAL)
    }

    fun hasScreenLock(): Boolean = context.getSystemService(KeyguardManager::class.java).isDeviceSecure

    /** As DER SubjectPublicKeyInfo, or null when this phone has no screen lock. */
    fun approvalKey(): ByteArray? = store.getCertificate(APPROVAL)?.publicKey?.encoded

    /** Ready for the unlock question. Null when the key is gone, for example because the screen lock was removed. */
    fun approval(): Signature? = try {
        (store.getKey(APPROVAL, null) as? PrivateKey)?.let { key ->
            Signature.getInstance(ECDSA).apply { if (EACH_USE) initSign(key) }
        }
    } catch (_: java.security.GeneralSecurityException) {
        null
    }

    /** Before Android 11 the key opens for a few seconds after the unlock, so it is taken up only then. */
    fun afterUnlock(signature: Signature) {
        if (!EACH_USE) signature.initSign(store.getKey(APPROVAL, null) as PrivateKey)
    }

    private fun make(alias: String, more: (KeyGenParameterSpec.Builder) -> Unit) {
        val spec = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .also(more)
            .build()
        KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, KEYSTORE).run {
            initialize(spec)
            generateKeyPair()
        }
    }

    private fun onlyAfterUnlock(spec: KeyGenParameterSpec.Builder) {
        spec.setUserAuthenticationRequired(true)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val kinds = KeyProperties.AUTH_BIOMETRIC_STRONG or KeyProperties.AUTH_DEVICE_CREDENTIAL
            spec.setUserAuthenticationParameters(0, kinds) // 0: a new unlock for every signature
        } else {
            @Suppress("DEPRECATION")
            spec.setUserAuthenticationValidityDurationSeconds(OPEN_SECONDS)
        }
    }

    companion object {
        /** From Android 11 on, one unlock opens the key for exactly one signature. */
        val EACH_USE = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
        private const val REQUEST = "request"
        private const val APPROVAL = "approval"
        private const val ECDSA = "SHA256withECDSA"
        private const val OPEN_SECONDS = 10
    }
}
