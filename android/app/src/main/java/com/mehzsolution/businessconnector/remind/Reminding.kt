package com.mehzsolution.businessconnector.remind

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import com.mehzsolution.businessconnector.App
import com.mehzsolution.businessconnector.MainActivity
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.remindersOf
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZonedDateTime
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

/** Once a day, in the morning, at no exact minute. The list in the app works without any of this. */
class Reminding(private val context: Context, private val store: Store) {
    private val notifications = context.getSystemService(NotificationManager::class.java)

    fun allowed(): Boolean = notifications.areNotificationsEnabled()

    fun setAlarm() {
        if (!allowed()) return
        val now = ZonedDateTime.now()
        val today = now.with(LocalTime.of(MORNING, 0))
        val next = if (today > now) today else today.plusDays(1)
        val alarm = PendingIntent.getBroadcast(
            context, 0, Intent(context, MorningReceiver::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        context.getSystemService(AlarmManager::class.java)
            .setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next.toInstant().toEpochMilli(), alarm)
    }

    suspend fun tell() {
        if (!allowed()) return
        val profile = store.profile().first()?.value ?: return
        val documents = store.list<Document>(Kind.DOCUMENT).first().map { it.value }
        val found = remindersOf(documents, profile, LocalDate.now())
        if (found.isEmpty()) return
        val name = context.getString(R.string.reminders)
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL, name, NotificationManager.IMPORTANCE_DEFAULT),
        )
        val open = Intent(context, MainActivity::class.java)
            .setAction(ACTION)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val touch = PendingIntent.getActivity(
            context, 0, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val late = found.count { it.late }
        val quiet = found.size - late
        val words = listOfNotNull(
            if (late > 0) context.resources.getQuantityString(R.plurals.late_invoices, late, late) else null,
            if (quiet > 0) context.resources.getQuantityString(R.plurals.quiet_quotes, quiet, quiet) else null,
        )
        // No names and no amounts: a notification can be read on a locked phone.
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(name)
            .setContentText(words.joinToString(". "))
            .setContentIntent(touch)
            .setAutoCancel(true)
            .build()
        notifications.notify(ID, notification)
    }

    companion object {
        const val ACTION = "com.mehzsolution.businessconnector.REMINDERS"
        private const val CHANNEL = "reminders"
        private const val ID = 1
        private const val MORNING = 9
    }
}

/** The morning alarm, and the start of the phone, which clears all alarms. */
class MorningReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val services = (context.applicationContext as App).services
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            services.reminding.setAlarm()
            return
        }
        val result = goAsync()
        services.scope.launch {
            try {
                services.reminding.tell()
                services.reminding.setAlarm()
            } finally {
                result.finish()
            }
        }
    }
}
