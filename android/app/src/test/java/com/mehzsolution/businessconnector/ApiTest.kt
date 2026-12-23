package com.mehzsolution.businessconnector

import com.mehzsolution.businessconnector.net.SignedOut
import com.mehzsolution.businessconnector.net.UpdateNeeded
import com.mehzsolution.businessconnector.net.Vault
import com.mehzsolution.businessconnector.rules.base64Url
import com.mehzsolution.businessconnector.rules.hex
import com.mehzsolution.businessconnector.rules.sha256
import com.mehzsolution.businessconnector.rules.wire
import java.io.File
import java.io.IOException
import java.util.Base64
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class ApiTest {
    private val server = MockWebServer()
    private val file = MemoryFile(signedIn())
    private val vault by lazy { Vault(file) }

    @Before fun start() = server.start()

    @After fun stop() = server.close()

    private fun proofOf(request: RecordedRequest): JsonObject {
        val body = checkNotNull(request.headers["DPoP"]).split(".")[1]
        return wire.parseToJsonElement(Base64.getUrlDecoder().decode(body).decodeToString()).jsonObject
    }

    private fun JsonObject.word(name: String) = this[name]?.jsonPrimitive?.content
    private val tokens = """{"access_token":"access-2","refresh_token":"refresh-1","expires_in":3600,"device_id":"device-1"}"""

    @Test
    fun `every request is signed for its own method and address, without the query`() = runBlocking {
        server.enqueue(json(200, "{}"))
        server.enqueue(json(200, "{}"))
        api(server, vault).get("/changes", mapOf("after" to "7"))
        api(server, vault).get("/changes", mapOf("after" to "7"))
        val (first, second) = List(2) { server.takeRequest() }
        assertEquals("/api/v1/changes?after=7", first.target)
        assertEquals("DPoP access-1", first.headers["Authorization"])
        assertEquals("android/1", first.headers["X-App-Version"])
        val proof = proofOf(first)
        assertEquals("GET", proof.word("htm"))
        assertEquals(server.url("/api/v1/changes").toString(), proof.word("htu"))
        assertEquals(base64Url(sha256("access-1".encodeToByteArray())), proof.word("ath"))
        assertTrue(checkNotNull(proof.word("jti")).length >= 16)
        assertNotEquals(proof.word("jti"), proofOf(second).word("jti"))
    }

    @Test
    fun `a wrong clock is corrected once and the difference is kept`() = runBlocking {
        val now = 1_800_000_000L
        server.enqueue(problem(401, "clock_is_off", ""","server_time":${now + 900}"""))
        server.enqueue(json(200, "{}"))
        assertTrue(api(server, vault, now = { now * 1000 }).get("/me").ok)
        server.takeRequest()
        assertEquals(now + 900, proofOf(server.takeRequest())["iat"]?.jsonPrimitive?.long)
        assertEquals(900L, file.content.clock)
        repeat(2) { server.enqueue(problem(401, "clock_is_off", ""","server_time":1""")) }
        assertThrows(IOException::class.java) { runBlocking { api(server, vault, now = { now * 1000 }).get("/me") } }
        assertEquals(4, server.requestCount)
    }

    @Test
    fun `many requests with an old token cause one renewal`() = runBlocking {
        file.content = signedIn(expiresAt = 0)
        server.enqueue(json(200, tokens))
        repeat(8) { server.enqueue(json(200, "{}")) }
        val api = api(server, vault)
        List(8) { async { api.get("/me") } }.awaitAll()
        val requests = List(9) { server.takeRequest() }
        assertEquals(1, requests.count { it.target == "/app/token" })
        assertTrue(requests.drop(1).all { it.headers["Authorization"] == "DPoP access-2" })
        assertNull("the token address knows no token hash", proofOf(requests[0]).word("ath"))
    }

    @Test
    fun `a renewal whose answer got lost is asked again with the same code`() = runBlocking {
        file.content = signedIn(expiresAt = 0)
        server.enqueue(lost())
        server.enqueue(json(200, tokens))
        server.enqueue(json(200, "{}"))
        assertTrue(api(server, vault).get("/me").ok)
        val (first, second) = List(2) { checkNotNull(server.takeRequest().body).utf8() }
        assertEquals(first, second)
        assertTrue("refresh_token=refresh-1" in first)
        assertEquals("access-2", file.content.session?.access)
    }

    @Test
    fun `a command without words can be sent`() = runBlocking {
        server.enqueue(json(200, "{}"))
        assertTrue(api(server, vault).call("POST", "/customers/a/remove").ok)
        assertEquals("POST", server.takeRequest().method)
    }

    @Test
    fun `a token that ended early is renewed and the request repeated`() = runBlocking {
        server.enqueue(problem(401, "sign_in_again"))
        server.enqueue(json(200, tokens))
        server.enqueue(json(200, "{}"))
        assertTrue(api(server, vault).get("/me").ok)
    }

    @Test
    fun `an ended access signs out and touches nothing else`() {
        file.content = signedIn(expiresAt = 0).copy(clock = 5)
        server.enqueue(json(400, """{"error":"invalid_grant"}"""))
        assertThrows(SignedOut::class.java) { runBlocking { api(server, vault).get("/me") } }
        assertNull(file.content.session)
        assertEquals(5L, file.content.clock)
        assertThrows(SignedOut::class.java) { runBlocking { api(server, vault).get("/me") } }
        assertEquals("nothing is asked without a sign-in", 1, server.requestCount)
    }

    @Test
    fun `no signal during a renewal is not a sign-out`() {
        file.content = signedIn(expiresAt = 0)
        repeat(3) { server.enqueue(lost()) }
        assertThrows(IOException::class.java) { runBlocking { api(server, vault).get("/me") } }
        assertEquals("refresh-1", file.content.session?.refresh)
        server.enqueue(json(502, "<html>"))
        assertThrows(IOException::class.java) { runBlocking { api(server, vault).get("/me") } }
        assertEquals("refresh-1", file.content.session?.refresh)
    }

    @Test
    fun `an old app is told so, and a refused proof is made new once`() {
        server.enqueue(problem(426, "update_needed"))
        assertThrows(UpdateNeeded::class.java) { runBlocking { api(server, vault).get("/me") } }
        server.enqueue(problem(401, "bad_proof"))
        server.enqueue(json(200, "{}"))
        assertTrue(runBlocking { api(server, vault).get("/me") }.ok)
    }

    @Test
    fun `a file is only kept when all of it arrived`() = runBlocking {
        val target = File.createTempFile("paper", ".pdf").apply { delete() }
        val good = "the paper"
        fun answer(sum: String) = MockResponse.Builder().setHeader("X-Content-SHA256", sum).body(good).build()
        server.enqueue(answer("0".repeat(64)))
        assertThrows(IOException::class.java) { runBlocking { api(server, vault).download("/files/a", target) } }
        assertFalse(target.exists())
        server.enqueue(answer(hex(sha256(good.encodeToByteArray()))))
        api(server, vault).download("/files/a", target)
        assertEquals(good, target.readText())
        target.delete()
        Unit
    }
}
