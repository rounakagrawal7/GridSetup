package ai.grid.android

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

/** Background check for DNA rooms that are waiting for a human decision. */
class DnaAlertWorker(
    appContext: Context,
    params: WorkerParameters,
) : Worker(appContext, params) {
    override fun doWork(): Result {
        val store = TokenStore(applicationContext)
        val baseUrl = normalizeBaseUrl(store.loadUrl())
        val token = store.loadToken()
        if (baseUrl.isBlank() || token.isBlank()) return Result.success()
        val rooms = try {
            fetchDnaRooms(baseUrl, token)
        } catch (_: Exception) {
            return if (runAttemptCount < 3) Result.retry() else Result.success()
        }
        val prefs = applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        rooms.forEach { room ->
            if (room.archived) return@forEach
            if (room.status != "review" && room.status != "proposed") return@forEach
            val key = "seen_${room.id}"
            val last = prefs.getString(key, "")
            if (last == room.updatedAt) return@forEach
            prefs.edit().putString(key, room.updatedAt).apply()
            notify(room)
        }
        return Result.success()
    }

    private fun notify(room: DnaRoom) {
        if (
            Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(
                applicationContext,
                Manifest.permission.POST_NOTIFICATIONS,
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val manager = applicationContext.getSystemService(
            Context.NOTIFICATION_SERVICE
        ) as NotificationManager
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(
                NotificationChannel(
                    CHANNEL,
                    "DNA review",
                    NotificationManager.IMPORTANCE_HIGH,
                )
            )
        }
        val intent = Intent(applicationContext, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pending = PendingIntent.getActivity(
            applicationContext,
            0,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(applicationContext, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("DNA proposal ready")
            .setContentText(room.title)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .setGroup("dna_review")
            .setOnlyAlertOnce(true)
            .setAutoCancel(true)
            .setContentIntent(pending)
            .build()
        NotificationManagerCompat.from(applicationContext)
            .notify(room.id.hashCode(), notification)
    }

    companion object {
        private const val CHANNEL = "dna_review"
        private const val PREFS = "dna_alerts"

        fun schedule(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = PeriodicWorkRequestBuilder<DnaAlertWorker>(
                15,
                TimeUnit.MINUTES,
            )
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                "dna-alerts",
                ExistingPeriodicWorkPolicy.KEEP,
                request,
            )
            val immediate = OneTimeWorkRequestBuilder<DnaAlertWorker>()
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(
                "dna-alerts-now",
                ExistingWorkPolicy.KEEP,
                immediate,
            )
        }
    }
}
