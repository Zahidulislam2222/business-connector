package com.mehzsolution.businessconnector.data

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.mehzsolution.businessconnector.App
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** Decides when to sync: at start, after each change, when the signal comes back, and while something is made. */
class Courier(
    private val context: Context,
    private val scope: CoroutineScope,
    private val sync: Sync,
    private val waiting: suspend () -> Long?,
    private val now: () -> Long = System::currentTimeMillis,
) {
    private val wake = Channel<Unit>(Channel.CONFLATED)

    @Volatile
    private var open = false

    /** Something changed here. Android finishes the job when the app is closed before that. */
    fun added() {
        val signal = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
        val work = OneTimeWorkRequestBuilder<SendWorker>()
            .setConstraints(signal)
            .setInitialDelay(FIRST_PAUSE, TimeUnit.MILLISECONDS)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, BACKOFF_SECONDS, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(WORK, ExistingWorkPolicy.KEEP, work)
        ask()
    }

    fun ask() {
        wake.trySend(Unit)
        if (!open) scope.launch { sync.run() }
    }

    /** The owner pulled the list, or the signal is back: nothing waits for the end of a pause. */
    fun askNow() {
        scope.launch {
            sync.endPauses()
            ask()
        }
    }

    fun watchSignal() {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        manager.registerDefaultNetworkCallback(
            object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) = askNow()
            },
        )
    }

    /** Runs while a screen of the app is visible. */
    suspend fun whileOpen() {
        open = true
        try {
            var pause = FIRST_PAUSE
            sync.run(opened = true)
            while (true) {
                // Nothing helps but an update, so the server is left alone until the app is opened again.
                if (sync.status.value.updateNeeded) awaitCancellation()
                val untilNext = waiting()?.let { (it - now()).coerceIn(SHORTEST, IDLE) } ?: IDLE
                val rest = if (sync.waitsForServer()) minOf(pause, untilNext) else untilNext
                val asked = withTimeoutOrNull(rest) { wake.receive() } != null
                pause = if (asked) FIRST_PAUSE else (pause * GROWTH_PERCENT / 100).coerceAtMost(LONGEST_PAUSE)
                sync.run(quick = !asked && rest < IDLE)
            }
        } finally {
            open = false
        }
    }

    private companion object {
        const val WORK = "send"
        const val FIRST_PAUSE = 5_000L
        const val LONGEST_PAUSE = 60_000L
        const val GROWTH_PERCENT = 150
        const val SHORTEST = 1_000L
        const val IDLE = 5 * 60_000L
        const val BACKOFF_SECONDS = 30L
    }
}

/** Sends what waits when the app is not open. */
class SendWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val app = applicationContext as App
        return if (app.services.sync.run()) Result.success() else Result.retry()
    }
}
