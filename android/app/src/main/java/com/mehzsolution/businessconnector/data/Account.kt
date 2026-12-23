package com.mehzsolution.businessconnector.data

import com.mehzsolution.businessconnector.net.Api
import com.mehzsolution.businessconnector.net.SignedOut
import com.mehzsolution.businessconnector.net.UpdateNeeded
import com.mehzsolution.businessconnector.net.Vault
import com.mehzsolution.businessconnector.rules.Me
import com.mehzsolution.businessconnector.rules.Profile
import java.io.IOException
import java.security.GeneralSecurityException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Whose copy this is. A sign-in into another business never mixes with the work of the one before. */
class Account(
    private val store: Store,
    private val vault: Vault,
    private val api: Api,
    private val forgetKeys: () -> Unit,
) {
    /** One sync at a time, and none while the copy is removed. */
    internal val running = Mutex()
    private val question = MutableStateFlow<String?>(null)
    private val untold = MutableStateFlow<String?>(null)

    /** Set while the owner has to decide what happens to unsent work of the earlier business: the new one's id. */
    val otherBusiness: StateFlow<String?> = question.asStateFlow()

    /**
     * Set when the server could not be told about a sign-out: the page on which the owner can remove this phone, or
     * empty when it is not known.
     */
    val notTold: StateFlow<String?> = untold.asStateFlow()

    fun seenNotTold() {
        untold.value = null
    }

    /**
     * Whatever is here without a known owner, such as after a removal that was cut short, never becomes a part of the
     * account that signs in now. This is done before the sign-in, because notes made after it belong to that account.
     */
    suspend fun beforeSignIn() = running.withLock {
        when {
            store.value(Values.BUSINESS) != null -> Unit
            store.unsentCount() == 0 -> store.wipe()
            else -> store.put(Values.NO_OWNER, "yes") // the owner is asked before it goes
        }
    }

    /** Before the first sync after a sign-in. It is tried again with every sync until the server answered. */
    internal suspend fun check() {
        if (question.value != null) return
        val answer = api.get("/profile")
        if (!answer.ok) throw IOException("no profile: ${answer.status}")
        val id = answer.read<Profile>().id
        val known = store.value(Values.BUSINESS)
        val strange = if (known == null) store.value(Values.NO_OWNER) != null else known != id
        when {
            !strange -> open(id)
            store.unsentCount() == 0 -> {
                store.wipe()
                open(id)
            }
            else -> question.value = id
        }
    }

    suspend fun startAgainWith(id: String) = running.withLock {
        store.wipe()
        open(id)
    }

    private suspend fun open(id: String) {
        store.put(Values.BUSINESS, id)
        question.value = null
        vault.change { it.copy(session = it.session?.copy(checked = true)) }
    }

    /**
     * Ends this phone's access. A running sync is stopped first, so that nothing is written after the removal and
     * nothing goes out with the next sign-in.
     */
    suspend fun signOut(removeCopy: Boolean) {
        val device = vault.session?.deviceId
        val page = store.valueAs<Me>(Values.ME)?.accountPage.orEmpty()
        val told = try {
            device == null || api.call("POST", "/devices/$device/remove").ok
        } catch (_: IOException) {
            false
        } catch (_: SignedOut) {
            true
        } catch (_: UpdateNeeded) {
            false
        }
        vault.change { it.copy(session = null, signIn = null) }
        try {
            forgetKeys()
        } catch (_: GeneralSecurityException) {
            // The copy has to go all the same. The next sign-in makes new keys, and the old ones open nothing.
        }
        api.stop()
        running.withLock {
            question.value = null
            if (removeCopy) store.wipe()
        }
        if (!told) untold.value = page
    }
}
