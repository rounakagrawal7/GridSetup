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

/** Local notifications for run completions, approvals and DNA reviews. */
internal object HostNotifications {
    private const val DNA_CHANNEL = "dna_review"
    private const val RUN_CHANNEL = "run_alerts"
    private const val PREFS = "host_alerts"

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun isRunFinishedSeen(context: Context, runId: String): Boolean =
        prefs(context).getString("run_done_$runId", "") == "1"

    fun markRunFinishedSeen(context: Context, runId: String) {
        if (runId.isBlank()) return
        prefs(context).edit().putString("run_done_$runId", "1").apply()
    }

    fun isApprovalSeen(context: Context, approvalId: String): Boolean =
        prefs(context).getString("approval_$approvalId", "") == "1"

    fun markApprovalSeen(context: Context, approvalId: String) {
        if (approvalId.isBlank()) return
        prefs(context).edit().putString("approval_$approvalId", "1").apply()
    }

    fun notifyApproval(
        context: Context,
        approvalId: String,
        tool: String,
        risk: String,
    ) {
        post(
            context = context,
            channelId = RUN_CHANNEL,
            channelName = "Run alerts",
            title = "GRID needs approval",
            body = "${tool.ifBlank { "tool" }} \u00b7 ${risk.ifBlank { "requires approval" }}",
            notificationId = "approval:$approvalId".hashCode(),
            group = "run_alerts",
        )
    }

    fun notifyRunFinished(context: Context, runId: String, text: String) {
        post(
            context = context,
            channelId = RUN_CHANNEL,
            channelName = "Run alerts",
            title = "GRID finished",
            body = text.trim().ifBlank { "Run completed." },
            notificationId = "run:$runId".hashCode(),
            group = "run_alerts",
        )
    }

    fun notifyRunError(context: Context, runId: String, text: String) {
        post(
            context = context,
            channelId = RUN_CHANNEL,
            channelName = "Run alerts",
            title = "GRID run failed",
            body = text.trim().ifBlank { "Run failed." },
            notificationId = "runerr:$runId".hashCode(),
            group = "run_alerts",
        )
    }

    private fun post(
        context: Context,
        channelId: String,
        channelName: String,
        title: String,
        body: String,
        notificationId: Int,
        group: String,
    ) {
        if (
            Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS,
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(
                NotificationChannel(
                    channelId,
                    channelName,
                    NotificationManager.IMPORTANCE_HIGH,
                )
            )
        }
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pending = PendingIntent.getActivity(
            context,
            notificationId,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val cleanBody = body.replace(Regex("\\s+"), " ").trim().take(220)
        val notification = NotificationCompat.Builder(context, channelId)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(cleanBody)
            .setStyle(NotificationCompat.BigTextStyle().bigText(cleanBody))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .setGroup(group)
            .setOnlyAlertOnce(true)
            .setAutoCancel(true)
            .setContentIntent(pending)
            .build()
        NotificationManagerCompat.from(context).notify(notificationId, notification)
    }
}

/**
 * Background check for host alerts: DNA rooms waiting for a human decision,
 * pending run approvals and recently finished/failed runs.
 */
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
            notifyRoom(room)
        }
        pollRuns(baseUrl, token)
        return Result.success()
    }

    private fun pollRuns(baseUrl: String, token: String) {
        val runs = try {
            fetchHostRunAlerts(baseUrl, token, limit = 20)
        } catch (_: Exception) {
            return
        }
        val nowSec = System.currentTimeMillis() / 1000.0
        val terminal = setOf("completed", "error", "failed", "cancelled", "timeout")
        val failed = setOf("error", "failed", "timeout")
        runs.forEach { run ->
            run.pendingApprovals.forEach { approval ->
                if (HostNotifications.isApprovalSeen(applicationContext, approval.approvalId)) {
                    return@forEach
                }
                HostNotifications.markApprovalSeen(applicationContext, approval.approvalId)
                HostNotifications.notifyApproval(
                    applicationContext,
                    approval.approvalId,
                    approval.tool,
                    approval.risk,
                )
            }
            if (run.status !in terminal) return@forEach
            if (run.finishedAt <= 0.0 || nowSec - run.finishedAt > 3600.0) return@forEach
            if (HostNotifications.isRunFinishedSeen(applicationContext, run.runId)) return@forEach
            HostNotifications.markRunFinishedSeen(applicationContext, run.runId)
            val text = when {
                run.error.isNotBlank() -> run.error
                run.result.isNotBlank() -> run.result
                run.displayPrompt.isNotBlank() -> run.displayPrompt
                else -> run.prompt
            }
            if (run.status in failed) {
                HostNotifications.notifyRunError(applicationContext, run.runId, text)
            } else {
                HostNotifications.notifyRunFinished(applicationContext, run.runId, text)
            }
        }
    }

    private fun notifyRoom(room: DnaRoom) {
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
            room.id.hashCode(),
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
