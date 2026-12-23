package com.mehzsolution.businessconnector.ui

import android.content.Intent
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.CreateDocument
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mehzsolution.businessconnector.BuildConfig
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.rules.Approval
import com.mehzsolution.businessconnector.rules.Config
import com.mehzsolution.businessconnector.rules.Device
import com.mehzsolution.businessconnector.rules.Devices
import com.mehzsolution.businessconnector.rules.Me
import com.mehzsolution.businessconnector.rules.Profile
import com.mehzsolution.businessconnector.rules.details
import com.mehzsolution.businessconnector.rules.wire
import com.mehzsolution.businessconnector.ui.theme.Space
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun SettingsScreen(go: Go) {
    val services = LocalServices.current
    val store = services.store
    val context = LocalContext.current
    val me by remember { store.watchAs<Me>(Values.ME) }.collectAsStateWithLifecycle(null)
    val config by remember { store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    val profile by remember { store.profile() }.collectAsStateWithLifecycle(null)
    val doing = rememberDoing("export")
    var leaving by remember { mutableStateOf(false) }
    var saved by remember { mutableStateOf(false) }
    val export = rememberLauncherForActivityResult(CreateDocument("application/zip")) { target ->
        if (target != null) {
            val part = File(store.files.shared, "export.zip")
            saved = false
            doing.ask({ services.online.export(part) }) {
                saved = withContext(Dispatchers.IO) {
                    try {
                        val out = context.contentResolver.openOutputStream(target) ?: throw IOException("no place")
                        out.use { part.inputStream().use { from -> from.copyTo(it) } }
                        true
                    } catch (_: IOException) {
                        false
                    } catch (_: SecurityException) {
                        false
                    } finally {
                        part.delete()
                    }
                }
                if (!saved) doing.trouble = Trouble("not_written")
            }
        }
    }
    val account = me?.accountPage
    Page(title = stringResource(R.string.settings), back = go::back, gap = ROWS) {
        val space = @Composable { Spacer(Modifier.height(Space.medium)) }
        me?.email?.takeIf(String::isNotBlank)?.let { email ->
            item {
                Soft(email)
                space()
            }
        }
        item { ListRow(stringResource(R.string.business_details), me?.business.orEmpty(), { go.to(At.Business) }, 0, 4) }
        item { ListRow(stringResource(R.string.reminder_days), "", { go.to(At.ReminderDays) }, 1, 4) }
        item {
            val on = stringResource(if (profile?.value?.aiOn == true) R.string.ai_is_on else R.string.ai_is_off)
            ListRow(stringResource(R.string.ai), on, { go.to(At.Ai) }, 2, 4)
        }
        item { ListRow(stringResource(R.string.devices), "", { go.to(At.Devices) }, 3, 4) }
        item { space() }
        item {
            val codes = me?.codesLeft ?: 0
            val words = pluralStringResource(R.plurals.codes_left, codes, codes) + ". " +
                stringResource(if (me?.hasSecondContact == true) R.string.contact_set else R.string.contact_missing)
            ListRow(
                stringResource(R.string.recovery), if (me == null) "" else words,
                { account?.let { openPage(context, it) } }, 0, 4,
            )
        }
        item {
            ListRow(
                stringResource(R.string.account_page), stringResource(R.string.opens_browser),
                { account?.let { openPage(context, it) } }, 1, 4,
            )
        }
        item {
            ListRow(
                stringResource(R.string.removal), stringResource(R.string.removal_text),
                { config?.let { openPage(context, it.removalPage) } }, 2, 4,
            )
        }
        item {
            ListRow(
                stringResource(R.string.export), stringResource(R.string.export_text),
                { export.launch("business-connector-export.zip") }, 3, 4,
            )
            if (doing.busy) StateWords(stringResource(R.string.export_working), Tone.WAIT)
            if (saved) StateWords(stringResource(R.string.export_done), Tone.GOOD)
            doing.trouble?.let { StateWords(troubleWords(it), Tone.BAD) }
        }
        item { space() }
        item {
            ListRow(
                stringResource(R.string.help), me?.supportEmail.orEmpty(),
                { config?.let { openPage(context, it.helpPage) } }, 0, 3,
            )
        }
        item {
            ListRow(
                stringResource(R.string.privacy), stringResource(R.string.opens_browser),
                { config?.let { openPage(context, it.privacyPage) } }, 1, 3,
            )
        }
        item { ListRow(stringResource(R.string.licences), "", { go.to(At.Licences) }, 2, 3) }
        item { space() }
        item { Soft(stringResource(R.string.version, BuildConfig.VERSION_NAME, BuildConfig.VERSION_CODE)) }
        item { SideButton(stringResource(R.string.sign_out), { leaving = true }, Modifier.padding(top = Space.small)) }
    }
    if (leaving) SignOut(go) { leaving = false }
}

@Composable
private fun SignOut(go: Go, close: () -> Unit) {
    val services = LocalServices.current
    val unsent by produceState(0) { value = services.store.unsentCount() }
    var remove by rememberSaveable { mutableStateOf(false) }
    fun leave() {
        close()
        services.scope.launch { services.account.signOut(remove) }
        if (!remove) go.back()
    }
    AlertDialog(
        onDismissRequest = close,
        title = { Text(stringResource(R.string.sign_out)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
                if (unsent > 0) StateWords(pluralStringResource(R.plurals.sign_out_unsent, unsent, unsent), Tone.BAD)
                Option(stringResource(R.string.sign_out_keep), !remove, { remove = false })
                Option(stringResource(R.string.sign_out_remove), remove, { remove = true })
            }
        },
        confirmButton = { WordButton(stringResource(R.string.sign_out), ::leave, bad = true) },
        dismissButton = { WordButton(stringResource(R.string.go_back), close) },
    )
}

/** What waits for the unlock: the fields as they will be, and the server's fingerprint of exactly them. */
private data class Waiting(val fields: List<String>, val fingerprint: String, val profile: Profile)

@Composable
fun BusinessScreen(go: Go) {
    val services = LocalServices.current
    val store = services.store
    val seen by remember { store.profile() }.collectAsStateWithLifecycle(null)
    val now = seen
    if (now == null) {
        Page(stringResource(R.string.business_details), go::back) { item { Loading() } }
        return
    }
    val opened = checkNotNull(rememberOpened(Kind.PROFILE, now.value))
    BusinessForm(go, opened, checkNotNull(rememberOpened(Kind.PROFILE, now.server ?: now.value)))
}

/**
 * Saves business details whose change needs the unlock. `wanted`: the details and the version they are made on. The
 * server is asked first; it names the fields that need the approval, and the owner sees exactly those.
 */
@Composable
fun detailsSender(doing: Doing, wanted: suspend () -> Pair<Profile, Int>, saved: suspend () -> Unit): () -> Unit {
    val services = LocalServices.current
    val approver = LocalApprover.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var waiting by remember { mutableStateOf<Waiting?>(null) }
    fun send(approval: Approval?) {
        var asked: Profile? = null
        doing.ask(
            {
                services.sync.run(quick = true) // smaller changes of this phone that still wait go first
                val (profile, version) = wanted()
                asked = profile
                services.online.saveDetails(profile, version, approval)
            },
            refused = { answer ->
                val problem = answer.problem
                val fingerprint = problem.fingerprint
                val profile = asked
                if (problem.error == "approval_needed" && fingerprint != null && profile != null) {
                    waiting = Waiting(problem.fields.map { it.field }, fingerprint, profile)
                    true
                } else {
                    waiting = null
                    openedPage(context, problem)
                }
            },
        ) { saved() }
    }
    val question = stringResource(R.string.unlock_details)
    waiting?.let { change ->
        Question(
            stringResource(R.string.approve_details_title), stringResource(R.string.approve_details_text),
            stringResource(R.string.approve),
            onYes = {
                waiting = null
                scope.launch {
                    when (val answer = approver.approve(question, "details", "profile", change.fingerprint)) {
                        is Approved.Yes -> send(answer.approval)
                        Approved.Cancelled -> doing.trouble = Trouble("not_unlocked")
                        // The server answers with the page on which this can be approved.
                        Approved.NoKey -> send(withoutKey(change.fingerprint))
                    }
                }
            },
            onNo = { waiting = null },
        ) {
            for (field in change.fields) {
                when (field) {
                    "legal_name" -> Text(stringResource(R.string.is_now, stringResource(R.string.legal_name), change.profile.legalName))
                    "tax_number" -> Text(stringResource(R.string.is_now, stringResource(R.string.tax_number), change.profile.taxNumber))
                    "payment_words" -> Text(stringResource(R.string.is_now, stringResource(R.string.payment_words), change.profile.paymentWords))
                }
            }
        }
    }
    return { send(null) }
}

@Composable
private fun BusinessForm(go: Go, opened: Profile, server: Profile) {
    val services = LocalServices.current
    val store = services.store
    val doing = rememberDoing()
    val config by remember { store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    var text by rememberSaveable { mutableStateOf(wire.encodeToString(opened)) }
    val form = remember(text) { wire.decodeFromString<Profile>(text) }
    var quoteDays by rememberSaveable { mutableStateOf(opened.quoteValidDays.toString()) }
    var invoiceDays by rememberSaveable { mutableStateOf(opened.invoiceDueDays.toString()) }
    val quoteRead = quoteDays.toIntOrNull()?.takeIf { it in 1..365 }
    val invoiceRead = invoiceDays.toIntOrNull()?.takeIf { it in 0..365 }

    fun change(how: Profile.() -> Profile) {
        text = wire.encodeToString(form.how())
    }

    fun whole() = form.copy(
        quoteValidDays = checkNotNull(quoteRead), invoiceDueDays = checkNotNull(invoiceRead),
    )

    val send = detailsSender(doing, { whole() to store.baseFor(opened) }) {
        store.settled(Kind.PROFILE, opened.id)
        go.back()
    }
    Page(
        title = stringResource(R.string.business_details), back = go::back,
        bottom = {
            MainButton(
                stringResource(R.string.save), enabled = quoteRead != null && invoiceRead != null, busy = doing.busy,
                onClick = {
                    if (whole().details == server.details) {
                        services.scope.launch { store.save(whole(), opened) }
                        go.back()
                    } else {
                        send()
                    }
                },
            )
        },
    ) {
        doing.trouble?.let { trouble ->
            item {
                val words = if (trouble.code == "no_signal") stringResource(R.string.details_no_signal) else troubleWords(trouble)
                Notice(words, Tone.BAD)
            }
        }
        item { Field(stringResource(R.string.legal_name), form.legalName, { change { copy(legalName = it) } }, hint = stringResource(R.string.needs_unlock)) }
        item { Field(stringResource(R.string.trading_name), form.tradingName, { change { copy(tradingName = it) } }) }
        item { Field(stringResource(R.string.address), form.address, { change { copy(address = it) } }, longest = 500, lines = 3) }
        item { Field(stringResource(R.string.legal_address), form.legalAddress, { change { copy(legalAddress = it) } }, longest = 500, lines = 2) }
        item { Field(stringResource(R.string.email), form.email, { change { copy(email = it) } }, longest = 254, keyboard = KeyboardType.Email) }
        item { Field(stringResource(R.string.phone), form.phone, { change { copy(phone = it) } }, longest = 40, keyboard = KeyboardType.Phone) }
        item { Field(stringResource(R.string.tax_number), form.taxNumber, { change { copy(taxNumber = it) } }, longest = 40, hint = stringResource(R.string.needs_unlock)) }
        item { Field(stringResource(R.string.payment_words), form.paymentWords, { change { copy(paymentWords = it) } }, longest = 1000, lines = 3, hint = stringResource(R.string.payment_hint)) }
        item { Tick(stringResource(R.string.prices_include_tax), form.pricesIncludeTax, { change { copy(pricesIncludeTax = it) } }) }
        item {
            Block {
                Heading(stringResource(R.string.currency))
                for (each in config?.currencies ?: listOf(form.currency)) {
                    Option(each, form.currency == each, { change { copy(currency = each) } })
                }
            }
        }
        item {
            Field(
                stringResource(R.string.valid_days_label), quoteDays, { quoteDays = it }, longest = 3, keyboard = KeyboardType.Number,
                problem = if (quoteRead == null) stringResource(R.string.days_wrong) else null,
            )
        }
        item {
            Field(
                stringResource(R.string.due_days_label), invoiceDays, { invoiceDays = it }, longest = 3, keyboard = KeyboardType.Number,
                problem = if (invoiceRead == null) stringResource(R.string.days_wrong) else null,
            )
        }
        item { Field(stringResource(R.string.terms), form.terms, { change { copy(terms = it) } }, longest = 4000, lines = 3) }
        item { Heading(stringResource(R.string.own_messages)) }
        item { Soft(stringResource(R.string.own_messages_about)) }
        items(MESSAGES.size) { at ->
            val (name, label) = MESSAGES[at]
            Field(
                stringResource(label), form.messages[name].orEmpty(), longest = 1000, lines = 2,
                onChange = { new ->
                    change { copy(messages = if (new.isBlank()) messages - name else messages + (name to new)) }
                },
            )
        }
        item { Field(stringResource(R.string.sign_off), form.signOff, { change { copy(signOff = it) } }, longest = 200) }
    }
}

private val MESSAGES = listOf(
    "send_quote" to R.string.message_send_quote,
    "send_invoice" to R.string.message_send_invoice,
    "chase_quote" to R.string.message_chase_quote,
    "chase_invoice" to R.string.message_chase_invoice,
)

@Composable
fun ReminderDaysScreen(go: Go) {
    val services = LocalServices.current
    val context = LocalContext.current
    val seen by remember { services.store.profile() }.collectAsStateWithLifecycle(null)
    val now = seen?.value
    var allowed by remember { mutableStateOf(services.reminding.allowed()) }
    val permission = rememberLauncherForActivityResult(RequestPermission()) {
        allowed = services.reminding.allowed()
        services.reminding.setAlarm()
    }
    if (now == null) {
        Page(stringResource(R.string.reminder_days), go::back) { item { Loading() } }
        return
    }
    val opened = checkNotNull(rememberOpened(Kind.PROFILE, now))
    var quote by rememberSaveable { mutableStateOf(opened.remindQuoteDays.toString()) }
    var invoice by rememberSaveable { mutableStateOf(opened.remindInvoiceDays.toString()) }
    val quoteRead = quote.toIntOrNull()?.takeIf { it in 0..90 }
    val invoiceRead = invoice.toIntOrNull()?.takeIf { it in 0..90 }
    Page(
        title = stringResource(R.string.reminder_days), back = go::back,
        bottom = {
            MainButton(stringResource(R.string.save), enabled = quoteRead != null && invoiceRead != null, onClick = {
                services.scope.launch {
                    services.store.changeReminders(opened, checkNotNull(quoteRead), checkNotNull(invoiceRead))
                }
                go.back()
            })
        },
    ) {
        item { Soft(stringResource(R.string.reminder_days_about)) }
        item {
            Field(
                stringResource(R.string.remind_quote), quote, { quote = it }, longest = 2, keyboard = KeyboardType.Number,
                problem = if (quoteRead == null) stringResource(R.string.days_wrong) else null,
            )
        }
        item {
            Field(
                stringResource(R.string.remind_invoice), invoice, { invoice = it }, longest = 2, keyboard = KeyboardType.Number,
                problem = if (invoiceRead == null) stringResource(R.string.days_wrong) else null,
            )
        }
        item {
            if (allowed) {
                StateWords(stringResource(R.string.notifications_on), Tone.GOOD)
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
                    Text(stringResource(R.string.notifications_off))
                    SideButton(stringResource(R.string.remind_me), {
                        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU) {
                            permission.launch(android.Manifest.permission.POST_NOTIFICATIONS)
                        }
                    })
                    WordButton(stringResource(R.string.open_settings), {
                        context.startActivity(
                            Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                                .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName),
                        )
                    })
                }
            }
        }
    }
}

/** What goes to which company, before anything goes there. */
@Composable
fun AiScreen(go: Go) {
    val services = LocalServices.current
    val context = LocalContext.current
    val config by remember { services.store.watchAs<Config>(Values.CONFIG) }.collectAsStateWithLifecycle(null)
    val profile by remember { services.store.profile() }.collectAsStateWithLifecycle(null)
    val doing = rememberDoing()
    val on = profile?.value?.aiOn == true
    val ai = config?.ai
    fun switch(to: Boolean) = doing.ask({ services.online.switchAi(to) }) { services.courier.ask() }
    Page(
        title = stringResource(R.string.ai), back = go::back,
        bottom = {
            if (!on) MainButton(stringResource(R.string.ai_agree), { switch(true) }, enabled = ai != null, busy = doing.busy)
        },
    ) {
        doing.trouble?.let { item { Notice(troubleWords(it), Tone.BAD) } }
        if (ai == null) {
            item { Soft(stringResource(R.string.ai_needs_signal)) }
            return@Page
        }
        item { StateWords(stringResource(if (on) R.string.ai_is_on else R.string.ai_is_off), if (on) Tone.GOOD else Tone.WAIT) }
        if (on && !ai.ready) item { Notice(aiWords(ai.whyNot), Tone.WAIT) }
        item { Text(stringResource(R.string.ai_what)) }
        item {
            Block {
                Heading(ai.speechCompany)
                Text(stringResource(R.string.ai_speech))
            }
        }
        item {
            Block {
                Heading(ai.writingCompany)
                Text(stringResource(R.string.ai_writing))
            }
        }
        item { Text(stringResource(R.string.ai_not_sent)) }
        if (on) item { Soft(stringResource(R.string.ai_today, ai.callsToday, ai.callsADay)) }
        item { WordButton(stringResource(R.string.privacy), { config?.let { openPage(context, it.privacyPage) } }) }
        if (on) item { SideButton(stringResource(R.string.ai_switch_off), { switch(false) }, enabled = !doing.busy) }
    }
}

@Composable
fun DevicesScreen(go: Go) {
    val services = LocalServices.current
    val kept by remember { services.store.watchAs<Devices>(Values.DEVICES) }.collectAsStateWithLifecycle(null)
    val doing = rememberDoing()
    var removing by remember { mutableStateOf<Device?>(null) }
    LaunchedEffect(Unit) { doing.ask({ services.online.devices() }) {} }
    Page(title = stringResource(R.string.devices), back = go::back) {
        doing.trouble?.let { item { Notice(troubleWords(it), Tone.WAIT) } }
        val devices = kept?.devices.orEmpty()
        if (devices.isEmpty() && doing.busy) item { Loading() }
        items(devices.size, { devices[it].id }) { at ->
            val device = devices[at]
            Block {
                Heading(device.name)
                Soft(stringResource(R.string.device_since, device.platform, momentWords(device.createdAt)))
                Soft(stringResource(if (device.canApprove) R.string.device_approves else R.string.device_approves_not))
                if (device.thisOne) {
                    StateWords(stringResource(R.string.this_phone), Tone.GOOD)
                } else {
                    WordButton(stringResource(R.string.remove), { removing = device }, bad = true)
                }
            }
        }
    }
    removing?.let { device ->
        Question(
            stringResource(R.string.remove_question, device.name), stringResource(R.string.remove_device_text),
            stringResource(R.string.remove),
            onYes = {
                removing = null
                doing.ask({
                    services.online.removeDevice(device.id)
                    services.online.devices()
                }) {}
            },
            onNo = { removing = null }, bad = true,
        )
    }
}

@Composable
fun LicencesScreen(go: Go) {
    val resources = LocalResources.current
    val texts by produceState(emptyList<String>()) {
        value = withContext(Dispatchers.IO) {
            resources.openRawResource(R.raw.licences).bufferedReader().readText().split("\n\n")
        }
    }
    Page(title = stringResource(R.string.licences), back = go::back) {
        if (texts.isEmpty()) item { Loading() }
        items(texts.size) { Text(texts[it].trim()) }
    }
}
