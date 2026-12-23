package com.mehzsolution.businessconnector.rules

import java.math.BigInteger
import java.security.MessageDigest
import java.security.interfaces.ECPublicKey
import java.util.Base64
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

fun base64Url(value: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(value)

fun sha256(value: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(value)

fun hex(value: ByteArray): String = value.joinToString("") { "%02x".format(it) }

/** The exact text that the approval key signs. */
fun approvalText(command: String, target: String, fingerprint: String, key: String): String =
    listOf("business-connector approval v1", command, target, fingerprint, key).joinToString("\n")

/** The proof of RFC 9449 that a request comes from this device: new for every request. */
object Proof {
    private const val SIZE = 32

    fun jwk(key: ECPublicKey): JsonObject = buildJsonObject {
        put("crv", "P-256")
        put("kty", "EC")
        put("x", base64Url(fixed(key.w.affineX)))
        put("y", base64Url(fixed(key.w.affineY)))
    }

    /** RFC 7638. The members of `jwk` are already in the order that the standard asks for. */
    fun thumbprint(key: ECPublicKey): String = base64Url(sha256(jwk(key).toString().encodeToByteArray()))

    /** What the key signs. `url` is without the query; `token` is null only for the token address. */
    fun unsigned(key: ECPublicKey, id: String, method: String, url: String, at: Long, token: String?): String {
        val head = buildJsonObject {
            put("typ", "dpop+jwt")
            put("alg", "ES256")
            put("jwk", jwk(key))
        }
        val body = buildJsonObject {
            put("jti", id)
            put("htm", method)
            put("htu", url)
            put("iat", JsonPrimitive(at))
            if (token != null) put("ath", base64Url(sha256(token.encodeToByteArray())))
        }
        return listOf(head, body).joinToString(".") { base64Url(it.toString().encodeToByteArray()) }
    }

    fun signed(unsigned: String, derSignature: ByteArray): String = unsigned + "." + base64Url(raw(derSignature))

    /** Java and the Android Keystore give a signature as DER; the proof needs the two plain numbers. */
    fun raw(der: ByteArray): ByteArray {
        require(der.size > 8 && der[0].toInt() == 0x30 && der[1] >= 0) { "not an ECDSA signature" }
        var at = 2
        fun number(): ByteArray {
            require(der[at].toInt() == 0x02) { "not an ECDSA signature" }
            val size = der[at + 1].toInt()
            val value = BigInteger(der.copyOfRange(at + 2, at + 2 + size))
            at += 2 + size
            return fixed(value)
        }
        return number() + number()
    }

    private fun fixed(value: BigInteger): ByteArray {
        val bytes = value.toByteArray().dropWhile { it.toInt() == 0 }.toByteArray()
        require(bytes.size <= SIZE) { "not a P-256 number" }
        return ByteArray(SIZE - bytes.size) + bytes
    }
}
