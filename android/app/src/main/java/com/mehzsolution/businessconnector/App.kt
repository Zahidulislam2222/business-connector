package com.mehzsolution.businessconnector

import android.app.Application
import android.content.Context
import android.os.Build
import com.mehzsolution.businessconnector.data.Account
import com.mehzsolution.businessconnector.data.AppDatabase
import com.mehzsolution.businessconnector.data.Courier
import com.mehzsolution.businessconnector.data.Online
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.data.Sync
import com.mehzsolution.businessconnector.media.Files
import com.mehzsolution.businessconnector.media.Photos
import com.mehzsolution.businessconnector.media.Recorder
import com.mehzsolution.businessconnector.net.Api
import com.mehzsolution.businessconnector.net.DeviceKeys
import com.mehzsolution.businessconnector.net.KeystoreSecretsFile
import com.mehzsolution.businessconnector.net.RequestKey
import com.mehzsolution.businessconnector.net.SecretsFile
import com.mehzsolution.businessconnector.net.SignIn
import com.mehzsolution.businessconnector.net.Vault
import com.mehzsolution.businessconnector.remind.Reminding
import com.mehzsolution.businessconnector.rules.Outbox
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/** The parts of the app, made once and handed on by constructors. */
class Services(
    context: Context,
    server: String,
    wayBack: String,
    secrets: SecretsFile = KeystoreSecretsFile(context),
    requestKey: RequestKey? = null,
) {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    val keys = DeviceKeys(context)
    val vault = Vault(secrets)
    val store: Store = Store(AppDatabase.open(context), Files(context)) { courier.added() }
    private val api = Api(server, "android/${BuildConfig.VERSION_CODE}", vault, requestKey ?: keys)
    val account = Account(store, vault, api, keys::forget)
    val sync = Sync(store, api, vault, account = account)
    val online = Online(api, store)
    val signIn = SignIn(server, wayBack, "${Build.MANUFACTURER} ${Build.MODEL}", vault, keys, api)
    val recorder = Recorder(context, scope, store)
    val photos = Photos(context, store)
    val reminding = Reminding(context, store)
    val courier: Courier = Courier(context, scope, sync, { Outbox.nextTime(store.waitingNow()) })

    fun start() {
        courier.watchSignal()
        scope.launch {
            recorder.recover()
            reminding.setAlarm()
        }
    }
}

class App : Application() {
    val services by lazy { Services(this, BuildConfig.SERVER, BuildConfig.WAY_BACK) }

    override fun onCreate() {
        super.onCreate()
        services.start()
    }
}
