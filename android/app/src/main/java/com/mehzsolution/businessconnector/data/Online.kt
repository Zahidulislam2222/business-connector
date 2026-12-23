package com.mehzsolution.businessconnector.data

import com.mehzsolution.businessconnector.net.Api
import com.mehzsolution.businessconnector.net.Reply
import com.mehzsolution.businessconnector.net.SignedOut
import com.mehzsolution.businessconnector.net.UpdateNeeded
import com.mehzsolution.businessconnector.rules.ActivityPage
import com.mehzsolution.businessconnector.rules.Approval
import com.mehzsolution.businessconnector.rules.Choice
import com.mehzsolution.businessconnector.rules.ClaudeRequest
import com.mehzsolution.businessconnector.rules.Decision
import com.mehzsolution.businessconnector.rules.Devices
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.IssueIn
import com.mehzsolution.businessconnector.rules.LastNumbers
import com.mehzsolution.businessconnector.rules.Message
import com.mehzsolution.businessconnector.rules.MessageIn
import com.mehzsolution.businessconnector.rules.Problem
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.ProfileSave
import com.mehzsolution.businessconnector.rules.Refusal
import com.mehzsolution.businessconnector.rules.RestoreState
import com.mehzsolution.businessconnector.rules.Switch
import com.mehzsolution.businessconnector.rules.forSaving
import com.mehzsolution.businessconnector.rules.wire
import java.io.File
import java.io.IOException

/** How a direct question to the server ended. */
sealed interface Answer<out T> {
    data class Done<T>(val value: T) : Answer<T>

    data class No(val problem: Problem) : Answer<Nothing>

    data object NoSignal : Answer<Nothing>

    /** Signed out or too old; the line at the top of the screen says what to do. */
    data object Stopped : Answer<Nothing>
}

/**
 * What needs a signal and is never put into the outbox: the owner approves what is true at that moment. When an
 * answer is lost, the very same question is asked again, which the server answers in the same way.
 */
class Online(private val api: Api, private val store: Store) {
    suspend fun document(id: String): Answer<Document> =
        ask({ api.get("/documents/$id") }) { it.read<Document>().also { fresh -> store.take(fresh) } }

    suspend fun issue(id: String, approval: Approval, confirmed: Boolean): Answer<Document> {
        val body = wire.encodeToString(IssueIn(approval, confirmed))
        return ask({ api.call("POST", "/documents/$id/issue", body) }) { reply ->
            reply.read<Document>().also { store.take(it) }
        }
    }

    suspend fun saveDetails(profile: Profile, version: Int, approval: Approval?): Answer<Profile> {
        val body = wire.encodeToString(ProfileSave(version, profile.forSaving(), approval))
        return ask({ api.call("PUT", "/profile", body) }) { reply ->
            reply.read<Profile>().also { store.take(it) }
        }
    }

    suspend fun switchAi(on: Boolean): Answer<Profile> =
        ask({ api.call("POST", "/profile/ai", wire.encodeToString(Switch(on))) }) { reply ->
            reply.read<Profile>().also { store.take(it) }
        }

    suspend fun message(document: String, wanted: MessageIn): Answer<Message> =
        ask({ api.call("POST", "/documents/$document/message", wire.encodeToString(wanted)) }) { reply ->
            reply.read<Message>().also { store.take(it) }
        }

    suspend fun pdfAgain(document: String): Answer<Unit> =
        ask({ api.call("POST", "/documents/$document/pdf") }) {}

    /** From this phone when it was loaded before. */
    suspend fun paper(pdf: String): Answer<File> = file(pdf, store.files.paper(pdf))

    suspend fun photo(id: String): Answer<File> {
        val here = store.file(id)?.let { store.files.note(it.name) }
        return if (here?.exists() == true) Answer.Done(here) else file(id, File(store.files.seen, "$id.jpg"))
    }

    private suspend fun file(id: String, target: File): Answer<File> =
        if (target.exists()) Answer.Done(target) else ask({ api.download("/files/$id", target) }) { target }

    suspend fun export(target: File): Answer<File> = ask({ api.download("/export", target) }) { target }

    suspend fun approve(request: ClaudeRequest, approval: Approval): Answer<Unit> = ask({
        api.call("POST", "/requests/${request.id}/approve", wire.encodeToString(Decision(approval)))
    }) {}

    suspend fun refuse(request: ClaudeRequest): Answer<Unit> = ask({
        api.call("POST", "/requests/${request.id}/refuse", wire.encodeToString(Refusal(request.fingerprint)))
    }) {}

    suspend fun activity(before: Long?): Answer<ActivityPage> {
        val query = if (before == null) emptyMap() else mapOf("before" to before.toString())
        return ask({ api.get("/activity", query) }) { reply ->
            reply.read<ActivityPage>().also { if (before == null) store.put(Values.ACTIVITY, reply.text) }
        }
    }

    suspend fun devices(): Answer<Devices> = ask({ api.get("/devices") }) { reply ->
        reply.read<Devices>().also { store.put(Values.DEVICES, reply.text) }
    }

    suspend fun removeDevice(id: String): Answer<Unit> = ask({ api.call("POST", "/devices/$id/remove") }) {}

    suspend fun lastNumbers(numbers: LastNumbers): Answer<Unit> =
        restore("/restore/numbers", wire.encodeToString(numbers))

    /** Taking a document back is like issuing it, so it needs the approval of exactly what was shown. */
    suspend fun decide(check: String, apply: Boolean, approval: Approval? = null): Answer<Unit> =
        restore("/restore/checks/$check", wire.encodeToString(Choice(apply, approval)))

    suspend fun closeCheck(): Answer<Unit> = restore("/restore/close", null)

    private suspend fun restore(path: String, body: String?): Answer<Unit> =
        ask({ api.call("POST", path, body) }) {
            it.read<RestoreState>()
            store.put(Values.RESTORE, it.text)
        }

    private suspend fun <T> ask(question: suspend () -> Reply, read: suspend (Reply) -> T): Answer<T> {
        repeat(TRIES) { tries ->
            try {
                val reply = question()
                if (reply.ok) return Answer.Done(read(reply))
                if (reply.status < SERVER_SIDE || tries == TRIES - 1) return Answer.No(reply.problem)
            } catch (_: SignedOut) {
                return Answer.Stopped
            } catch (_: UpdateNeeded) {
                return Answer.Stopped
            } catch (_: IOException) {
                // No answer. The same question again does no harm.
            }
        }
        return Answer.NoSignal
    }

    private companion object {
        const val TRIES = 3
        const val SERVER_SIDE = 500
    }
}
