package com.yingyue.app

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
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

/**
 * 提醒通知（02 §2.3.7）。各级别对应不同通知渠道，学生可在系统设置中单独关闭。
 * 测试版尚未接入 OPPO 推送：提醒由云端到点排好，App 打开、下拉刷新和后台每 15 分钟拉取时显示。
 */
object Notifier {
    const val CH_URGENT = "urgent"
    const val CH_EVENT = "event"
    const val CH_NORMAL = "normal"
    const val CH_BRIEF = "brief"
    const val EXTRA_EVENT = "event_id"
    const val EXTRA_CARD = "card_id"

    fun createChannels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_URGENT, "紧急：即将截止、冲突、改期", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "24 小时内截止的确认、时间冲突、改期与取消" })
        nm.createNotificationChannel(NotificationChannel(CH_EVENT, "事项：笔试面试开始前", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "前一晚、开始前 1 小时、开始前 15 分钟" })
        nm.createNotificationChannel(NotificationChannel(CH_NORMAL, "普通：新通知、沉默与跟进", NotificationManager.IMPORTANCE_DEFAULT))
        nm.createNotificationChannel(NotificationChannel(CH_BRIEF, "每日简报", NotificationManager.IMPORTANCE_LOW))
    }

    fun canNotify(ctx: Context): Boolean =
        (Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED) && NotificationManagerCompat.from(ctx).areNotificationsEnabled()

    fun show(ctx: Context, r: ReminderItem) {
        if (!canNotify(ctx)) return
        val ch = when (r.level) { "urgent" -> CH_URGENT; "event" -> CH_EVENT; "brief" -> CH_BRIEF; else -> CH_NORMAL }
        val open = Intent(ctx, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            r.event_id?.let { putExtra(EXTRA_EVENT, it) }
            if (r.kind.startsWith("card:")) r.kind.removePrefix("card:").toIntOrNull()?.let { putExtra(EXTRA_CARD, it) }
        }
        val pi = PendingIntent.getActivity(ctx, r.id, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val title = if (r.missed) "（错过的提醒）${r.title}" else r.title
        val n = NotificationCompat.Builder(ctx, ch)
            .setSmallIcon(R.drawable.ic_notify)
            .setContentTitle(title)
            .setContentText(r.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(r.body))
            .setContentIntent(pi)
            .setAutoCancel(true)
            .setPriority(if (ch == CH_NORMAL) NotificationCompat.PRIORITY_DEFAULT else NotificationCompat.PRIORITY_HIGH)
            .setCategory(if (ch == CH_NORMAL) NotificationCompat.CATEGORY_MESSAGE else NotificationCompat.CATEGORY_REMINDER)
            .build()
        try {
            NotificationManagerCompat.from(ctx).notify(r.id, n)
        } catch (_: SecurityException) {
        }
    }

    /** 拉取已到点的提醒并显示，然后回执。返回显示的条数。 */
    suspend fun pull(ctx: Context): Int {
        val store = Store(ctx)
        if (store.token == null) return 0
        // 没有通知权限时不拉取、不回执：提醒留在云端，权限打开后再显示，不会被"已送达"吞掉
        if (!canNotify(ctx)) return 0
        val api = Net.api(store)
        val due = api.dueReminders()
        due.forEach { show(ctx, it) }
        if (due.isNotEmpty()) api.ack(Ack(due.map { it.id }))
        store.lastPull = System.currentTimeMillis()
        return due.size
    }

    fun schedule(ctx: Context) {
        val c = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
        WorkManager.getInstance(ctx).enqueueUniquePeriodicWork(
            "pull", ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<PullWorker>(15, TimeUnit.MINUTES).setConstraints(c).build(),
        )
    }

    fun pullOnce(ctx: Context) {
        WorkManager.getInstance(ctx).enqueueUniqueWork("pull_once", ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<PullWorker>().build())
    }
}

class PullWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = try {
        Notifier.pull(applicationContext)
        Result.success()
    } catch (_: Exception) {
        Result.retry()
    }
}
