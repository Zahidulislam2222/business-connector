package com.mehzsolution.businessconnector

import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.text
import com.mehzsolution.businessconnector.net.Api
import com.mehzsolution.businessconnector.net.RequestKey
import com.mehzsolution.businessconnector.net.Secrets
import com.mehzsolution.businessconnector.net.SecretsFile
import com.mehzsolution.businessconnector.net.Session
import com.mehzsolution.businessconnector.net.Vault
import com.mehzsolution.businessconnector.rules.Capture
import com.mehzsolution.businessconnector.rules.Customer
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.rules.Price
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.TaxRate
import com.mehzsolution.businessconnector.rules.wire
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import mockwebserver3.SocketEffect

class MemoryFile(var content: Secrets = Secrets()) : SecretsFile {
    override fun read() = content

    override fun write(secrets: Secrets) {
        content = secrets
    }
}

class PcKey : RequestKey {
    private val pair = KeyPairGenerator.getInstance("EC")
        .apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
    override val public = pair.public as ECPublicKey

    override fun sign(text: ByteArray): ByteArray = Signature.getInstance("SHA256withECDSA").run {
        initSign(pair.private)
        update(text)
        sign()
    }
}

const val FAR = 4_000_000_000_000L

fun signedIn(expiresAt: Long = FAR, checked: Boolean = true) =
    Secrets(Session("access-1", "refresh-1", expiresAt, "device-1", approves = true, checked = checked))

fun api(server: MockWebServer, vault: Vault, now: () -> Long = System::currentTimeMillis) =
    Api(server.url("/").toString().trimEnd('/'), "android/1", vault, PcKey(), now)

fun json(status: Int, body: String): MockResponse =
    MockResponse.Builder().code(status).setHeader("Content-Type", "application/json").body(body).build()

fun lost(): MockResponse = MockResponse.Builder().onResponseStart(SocketEffect.CloseSocket()).build()

/** The rules of the real server that syncing depends on: versions, one counter, removal marks, a generation. */
class SmallServer : Dispatcher() {
    data class Row(val record: Kept, val change: Long, val removed: Boolean)

    val rows = linkedMapOf<String, Row>()
    val files = mutableSetOf<String>()
    val calls = mutableListOf<String>()
    var counter = 0L
    var generation = 1
    var restoredCounter: Long? = null
    var pageSize = 200

    /** How often a first load is told to begin again, as after a day. */
    var beginAgain = 0
    private var place = 0

    /** Answers that take the place of the usual one, by "METHOD /path". */
    val instead = mutableMapOf<String, ArrayDeque<MockResponse?>>()

    /** Happens on the phone while the server works on this request. */
    val meanwhile = mutableMapOf<String, () -> Unit>()

    /** The request is done, but its answer gets lost, also when the client asks again at once. */
    val losesAnswer = mutableSetOf<String>()

    init {
        put(Profile("business", 1))
    }

    fun put(record: Kept, removed: Boolean = false) {
        rows[record.id] = Row(record, ++counter, removed)
    }

    inline fun <reified T : Kept> find(id: String) = rows[id]?.takeIf { !it.removed }?.record as T?

    override fun dispatch(request: RecordedRequest): MockResponse {
        val path = request.url.encodedPath.removePrefix("/api/v1")
        val name = "${request.method} $path"
        calls += name
        meanwhile.remove(name)?.invoke()
        instead[name]?.removeFirstOrNull()?.let { return it }
        val answer = answer(request, path)
        return if (name in losesAnswer) lost() else answer
    }

    private fun answer(request: RecordedRequest, path: String): MockResponse {
        val parts = path.trim('/').split("/")
        val body = request.body?.utf8()?.takeIf { it.startsWith("{") }?.let { wire.parseToJsonElement(it).jsonObject }
        return when {
            path == "/changes" -> changes(request)
            parts[0] == "files" -> {
                files += parts[1]
                json(200, """{"id":"${parts[1]}","kind":"photo","size":1,"sha256":""}""")
            }
            parts.getOrNull(2) == "remove" -> {
                val row = rows[parts[1]] ?: return problem(404, "not_found")
                put(row.record, removed = true)
                json(200, """{"done":true}""")
            }
            parts[0] == "captures" && request.method == "PUT" -> capture(parts[1], checkNotNull(body))
            parts.getOrNull(2) == "mark" -> {
                val old = find<Document>(parts[1]) ?: return problem(404, "not_found")
                val word = checkNotNull(body)["mark"]?.jsonPrimitive?.content.orEmpty()
                answerWith(old.copy(version = old.version + 1, state = if (word == "undo") "issued" else word))
            }
            path.startsWith("/restore/") -> json(200, """{"checks_open":true}""")
            request.method == "PUT" -> save(parts, checkNotNull(body))
            else -> problem(404, "not_found")
        }
    }

    private fun answerWith(record: Kept): MockResponse {
        put(record)
        return json(200, record.text())
    }

    private fun capture(id: String, body: JsonObject): MockResponse {
        find<Capture>(id)?.let { return json(200, it.text()) }
        val note = wire.decodeFromString<Capture>(JsonObject(body + ("id" to JsonPrimitive(id))).toString())
        val names = listOfNotNull(note.voiceId) + note.photoIds
        val missing = names.filter { it !in files }
        return answerWith(note.copy(version = 1, state = if (missing.isEmpty()) "kept" else "uploading", missingFiles = missing))
    }

    private fun save(parts: List<String>, body: JsonObject): MockResponse {
        val kind = Kind.entries.first { it.path == parts[0] }
        val id = parts.getOrNull(1) ?: "business"
        val base = body.getValue("version").jsonPrimitive.int
        val row = rows[id]
        if (row?.removed == true) return problem(410, "removed_elsewhere")
        if (row == null && base != 0) return problem(404, "not_found")
        val content: Map<String, JsonElement> = body["profile"]?.jsonObject ?: body
        val version = (row?.record?.version ?: 0) + 1
        val new = kind.read(JsonObject(content + mapOf("id" to JsonPrimitive(id), "version" to JsonPrimitive(version))).toString())
        if (row != null && same(row.record, new)) return json(200, row.record.text())
        if (row != null && row.record.version != base) {
            val current = """{"change":${row.change},"kind":"${kind.word}","id":"$id","removed":false,"${kind.word}":${row.record.text()}}"""
            return json(409, """{"error":"changed_elsewhere","message":"x","current":$current}""")
        }
        return answerWith(new)
    }

    private fun same(one: Kept, other: Kept) = when (one) {
        is Customer -> one.copy(version = 0) == (other as Customer).copy(version = 0)
        is Price -> one.copy(version = 0) == (other as Price).copy(version = 0)
        is TaxRate -> one.copy(version = 0) == (other as TaxRate).copy(version = 0)
        is Document -> one.copy(version = 0) == (other as Document).copy(version = 0)
        else -> false
    }

    private fun changes(request: RecordedRequest): MockResponse {
        val after = request.url.queryParameter("after")?.toLong() ?: 0
        val known = request.url.queryParameter("generation")?.toInt() ?: generation
        val restored = restoredCounter ?: "null"
        if (known != generation || after > counter) {
            return json(200, """{"generation":$generation,"reload":true,"cursor":0,"more":false,"changes":[],"restored_counter":$restored}""")
        }
        // A first load is counted by places below zero, so an app that calculates with the cursor fails here.
        val first = after <= 0
        if (after < 0 && beginAgain-- > 0) {
            return json(200, """{"generation":$generation,"reload":true,"cursor":0,"more":false,"changes":[],"restored_counter":$restored}""")
        }
        if (after == 0L) place = 0
        val found = if (first) {
            rows.values.filter { !it.removed }.sortedBy { it.change }.drop(place)
        } else {
            rows.values.filter { it.change > after }.sortedBy { it.change }
        }
        val page = found.take(pageSize)
        if (first) place += page.size
        val changes = JsonArray(
            page.map { row ->
                val kind = Kind.of(row.record).word
                val about = mapOf(
                    "change" to JsonPrimitive(row.change), "kind" to JsonPrimitive(kind),
                    "id" to JsonPrimitive(row.record.id), "removed" to JsonPrimitive(row.removed),
                )
                JsonObject(if (row.removed) about else about + (kind to wire.parseToJsonElement(row.record.text())))
            },
        )
        val more = found.size > page.size
        val cursor = if (more && first) -1000L + place else if (more) page.last().change else counter
        return json(200, """{"generation":$generation,"reload":false,"cursor":$cursor,"more":$more,"changes":$changes,"restored_counter":$restored}""")
    }
}

fun problem(status: Int, code: String, more: String = "") =
    json(status, """{"error":"$code","message":"The server's words"$more}""")
