package com.mehzsolution.businessconnector.rules

import java.math.BigInteger
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.util.Base64
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SigningTest {
    private val pair = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }
        .generateKeyPair()
    private val key = pair.public as ECPublicKey

    private fun part(text: String) =
        wire.parseToJsonElement(Base64.getUrlDecoder().decode(text).decodeToString()).jsonObject

    @Test
    fun `the thumbprint of the standard's own kind of key`() {
        // RFC 9449 names this key and its thumbprint in its examples.
        fun number(text: String) = BigInteger(1, Base64.getUrlDecoder().decode(text))
        val point = java.security.spec.ECPoint(
            number("l8tFrhx-34tV3hRICRDY9zCkDlpBhF42UQUfWVAWBFs"),
            number("9VE4jf_Ok_o64zbTTlcuNJajHmt6v9TDVrU0CdvGRDA"),
        )
        val known = java.security.KeyFactory.getInstance("EC")
            .generatePublic(java.security.spec.ECPublicKeySpec(point, key.params)) as ECPublicKey
        assertEquals("0ZcOCORZNYy-DWpqq30jZyJGHTN0d2HglBV3uiguA4I", Proof.thumbprint(known))
    }

    @Test
    fun `a proof says what it is for and carries a raw signature`() {
        repeat(200) { // short numbers inside a signature come up now and then
            val unsigned = Proof.unsigned(key, "a".repeat(22), "PUT", "https://x.test/api/v1/me", 1_800_000_000, "token")
            val der = Signature.getInstance("SHA256withECDSA").run {
                initSign(pair.private)
                update(unsigned.encodeToByteArray())
                sign()
            }
            val (head, body, signature) = Proof.signed(unsigned, der).split(".")
            val raw = Base64.getUrlDecoder().decode(signature)
            assertEquals(64, raw.size)
            assertTrue(
                Signature.getInstance("SHA256withECDSAinP1363Format").run {
                    initVerify(key)
                    update("$head.$body".encodeToByteArray())
                    verify(raw)
                },
            )
            assertEquals("dpop+jwt", part(head)["typ"]?.jsonPrimitive?.content)
            assertEquals("ES256", part(head)["alg"]?.jsonPrimitive?.content)
            assertEquals(Proof.jwk(key), part(head)["jwk"])
            assertEquals("https://x.test/api/v1/me", part(body)["htu"]?.jsonPrimitive?.content)
            assertEquals(base64Url(sha256("token".encodeToByteArray())), part(body)["ath"]?.jsonPrimitive?.content)
            assertTrue(part(body)["iat"]?.jsonPrimitive?.isString == false)
        }
    }

    @Test
    fun `the token address gets a proof without a token hash`() {
        val body = Proof.unsigned(key, "a".repeat(22), "POST", "https://x.test/app/token", 1, null).split(".")[1]
        assertNull(part(body)["ath"])
    }
}
