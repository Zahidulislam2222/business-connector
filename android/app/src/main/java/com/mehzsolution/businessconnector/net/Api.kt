package com.mehzsolution.businessconnector.net

import com.mehzsolution.businessconnector.rules.Problem
import com.mehzsolution.businessconnector.rules.Proof
import com.mehzsolution.businessconnector.rules.Tokens
import com.mehzsolution.businessconnector.rules.base64Url
import com.mehzsolution.businessconnector.rules.hex
import com.mehzsolution.businessconnector.rules.wire
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.FormBody
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response

/** The sign-in ended. What is on this phone stays. */
class SignedOut : Exception()

/** The server does not work with this version of the app any more. */
class UpdateNeeded : Exception()

/** One answer of the server. */
class Reply(val status: Int, val text: String) {
    val ok get() = status in 200..299

    val problem: Problem by lazy {
        try {
            wire.decodeFromString<Problem>(text)
        } catch (_: IllegalArgumentException) {
            Problem() // something between us and the server answered
        }
    }

    inline fun <reified T> read(): T = try {
        wire.decodeFromString<T>(text)
    } catch (problem: IllegalArgumentException) { // what the reader throws for text that is no JSON or has other fields
        throw IOException("an answer that this app cannot read", problem)
    }
}

/** Talks to the server. Every request is signed with this phone's key; no answer and no address is ever logged. */
class Api(
    private val server: String,
    private val version: String,
    private val vault: Vault,
    private val key: RequestKey,
    private val now: () -> Long = System::currentTimeMillis,
    http: OkHttpClient = OkHttpClient(),
) {
    private val http = http.newBuilder()
        .connectTimeout(CONNECT_SECONDS, TimeUnit.SECONDS)
        .readTimeout(ANSWER_SECONDS, TimeUnit.SECONDS)
        .writeTimeout(ANSWER_SECONDS, TimeUnit.SECONDS)
        .followRedirects(false)
        .build()
    private val uploads = this.http.newBuilder()
        .callTimeout(UPLOAD_SECONDS, TimeUnit.SECONDS)
        .build()
    private val renewing = Mutex()

    /** Ends every question that is still open. Whoever asked gets no answer. */
    fun stop() = http.dispatcher.cancelAll()

    suspend fun get(path: String, query: Map<String, String> = emptyMap()): Reply = call("GET", path, query = query)

    suspend fun call(
        method: String,
        path: String,
        body: String? = null,
        query: Map<String, String> = emptyMap(),
    ): Reply = send(http, method, path, content(method, body), query) { Reply(it.code, it.body.string()) }

    /** A command without words still has a body for OkHttp, an empty one. */
    private fun content(method: String, body: String?): RequestBody? = when {
        body != null -> body.toRequestBody(JSON)
        method == "GET" || method == "DELETE" -> null
        else -> ByteArray(0).toRequestBody()
    }

    suspend fun upload(id: String, file: File, media: String, sha256: String): Reply {
        val headers = mapOf("X-Content-SHA256" to sha256)
        return send(uploads, "PUT", "/files/$id", file.asRequestBody(media.toMediaType()), headers = headers) {
            Reply(it.code, it.body.string())
        }
    }

    /** Puts the content in place only when all of it arrived. */
    suspend fun download(path: String, target: File): Reply = send(uploads, "GET", path, null) { answer ->
        if (!answer.isSuccessful) return@send Reply(answer.code, answer.body.string())
        val part = File(target.path + ".part")
        val digest = MessageDigest.getInstance("SHA-256")
        target.parentFile?.mkdirs()
        part.outputStream().use { out ->
            val source = answer.body.byteStream()
            val piece = ByteArray(PIECE)
            while (true) {
                val size = source.read(piece)
                if (size < 0) break
                digest.update(piece, 0, size)
                out.write(piece, 0, size)
            }
        }
        val expected = answer.header("X-Content-SHA256")
        if ((expected != null && expected != hex(digest.digest())) || !part.renameTo(target)) {
            part.delete()
            throw IOException("the file did not arrive whole")
        }
        Reply(answer.code, "")
    }

    suspend fun swapCode(code: String, verifier: String, wayBack: String): Reply = token(
        mapOf(
            "grant_type" to "authorization_code",
            "code" to code,
            "code_verifier" to verifier,
            "redirect_uri" to wayBack,
        ),
    )

    private suspend fun <T> send(
        client: OkHttpClient,
        method: String,
        path: String,
        body: RequestBody?,
        query: Map<String, String> = emptyMap(),
        headers: Map<String, String> = emptyMap(),
        read: (Response) -> T,
    ): T = withContext(Dispatchers.IO) {
        val address = "$server/api/v1$path"
        val repaired = mutableSetOf<String>()
        while (true) {
            val access = access()
            val request = Request.Builder()
                .url(address + queryText(query))
                .method(method, body)
                .header("Authorization", "DPoP $access")
                .header("DPoP", proof(method, address, access))
                .header("X-App-Version", version)
            headers.forEach(request::header)
            client.newCall(request.build()).execute().use { answer ->
                when (answer.code) {
                    UPDATE -> throw UpdateNeeded()
                    UNAUTHORIZED -> {
                        val problem = Reply(answer.code, answer.body.string()).problem
                        if (!repaired.add(problem.error)) throw IOException("refused twice: ${problem.error}")
                        repair(problem, access)
                    }
                    else -> return@withContext read(answer)
                }
            }
        }
        @Suppress("UNREACHABLE_CODE")
        error("not reached")
    }

    /** Each kind of refusal has one cure, and each cure is tried once. */
    private suspend fun repair(problem: Problem, access: String) {
        when (problem.error) {
            "clock_is_off" -> setClock(problem)
            "sign_in_again" -> renew(access)
            "bad_proof" -> Unit // a new proof is made for the next try
            else -> throw IOException("refused: ${problem.error}")
        }
    }

    private fun setClock(problem: Problem) {
        val server = problem.serverTime ?: throw IOException("the server did not say its time")
        vault.change { it.copy(clock = server - now() / 1000) }
    }

    private suspend fun access(): String {
        val session = vault.session ?: throw SignedOut()
        return if (session.expiresAt > now() + SOON) session.access else renew(session.access)
    }

    /** One renewal at a time. Whoever waited here uses what the first one got. */
    private suspend fun renew(used: String): String = renewing.withLock {
        val session = vault.session ?: throw SignedOut()
        if (session.access != used) return session.access
        val answer = token(mapOf("grant_type" to "refresh_token", "refresh_token" to session.refresh))
        if (answer.ok) {
            val fresh = answer.read<Tokens>()
            vault.change { it.copy(session = it.session?.with(fresh)) }
            return fresh.accessToken
        }
        if (answer.problem.error == "invalid_grant") {
            vault.change { if (it.session?.refresh == session.refresh) it.copy(session = null) else it }
            throw SignedOut()
        }
        throw IOException("no renewal: ${answer.status}")
    }

    private fun Session.with(tokens: Tokens) = copy(
        access = tokens.accessToken,
        refresh = tokens.refreshToken,
        expiresAt = now() + tokens.expiresIn * 1000,
        deviceId = tokens.deviceId,
    )

    /** The same question can be asked again when its answer got lost: the renewal code stays the same. */
    private suspend fun token(form: Map<String, String>): Reply = withContext(Dispatchers.IO) {
        val address = "$server/app/token"
        val fields = FormBody.Builder().add("client_id", CLIENT)
        form.forEach(fields::add)
        var lost = 0
        var clockSet = false
        while (true) {
            val request = Request.Builder()
                .url(address)
                .post(fields.build())
                .header("DPoP", proof("POST", address, null))
                .header("X-App-Version", version)
                .build()
            val answer = try {
                http.newCall(request).execute().use { Reply(it.code, it.body.string()) }
            } catch (problem: IOException) {
                if (++lost >= TOKEN_TRIES) throw problem
                continue
            }
            if (answer.status == UPDATE) throw UpdateNeeded()
            if (answer.problem.reason != "clock_is_off" || clockSet) return@withContext answer
            setClock(answer.problem)
            clockSet = true
        }
        @Suppress("UNREACHABLE_CODE")
        error("not reached")
    }

    private fun proof(method: String, address: String, token: String?): String {
        val at = now() / 1000 + vault.secrets.value.clock
        val unsigned = Proof.unsigned(key.public, randomText(PROOF_ID_SIZE), method, address, at, token)
        return Proof.signed(unsigned, key.sign(unsigned.encodeToByteArray()))
    }

    private fun queryText(query: Map<String, String>) =
        if (query.isEmpty()) "" else query.entries.joinToString("&", "?") { "${it.key}=${it.value}" }

    companion object {
        const val CLIENT = "android"
        private val JSON = "application/json".toMediaType()
        private val random = SecureRandom()
        private const val CONNECT_SECONDS = 10L
        private const val ANSWER_SECONDS = 30L
        private const val UPLOAD_SECONDS = 120L
        private const val UNAUTHORIZED = 401
        private const val UPDATE = 426
        private const val TOKEN_TRIES = 3
        private const val SOON = 30_000L
        private const val PIECE = 64 * 1024
        private const val PROOF_ID_SIZE = 16

        fun randomText(bytes: Int): String = base64Url(ByteArray(bytes).also(random::nextBytes))
    }
}
