package com.yingyue.app

import android.app.Application
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.mutableStateOf
import androidx.lifecycle.lifecycleScope
import com.yingyue.app.ui.AppRoot
import com.yingyue.app.ui.YingyueTheme
import kotlinx.coroutines.launch

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        Notifier.createChannels(this)
        Notifier.schedule(this)
    }
}

class MainActivity : ComponentActivity() {
    /** 从通知点进来时要打开的事项；从其他应用分享进来的文字 */
    val openEvent = mutableStateOf<Int?>(null)
    val sharedText = mutableStateOf<String?>(null)
    val sharedImage = mutableStateOf<android.net.Uri?>(null)
    val openCard = mutableStateOf<Int?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 夜空风始终是深色，状态栏用浅色图标
        if (com.yingyue.app.ui.Night) enableEdgeToEdge(androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT))
        // 温暖风始终是浅色，状态栏用深色图标
        else if (com.yingyue.app.ui.Warm) enableEdgeToEdge(
            androidx.activity.SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            androidx.activity.SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT))
        else enableEdgeToEdge()
        handle(intent)
        setContent { YingyueTheme { AppRoot(this) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    override fun onResume() {
        super.onResume()
        // 打开 App 时立即拉取一次提醒（推送接入前的主要送达途径）
        lifecycleScope.launch { runCatching { Notifier.pull(this@MainActivity) } }
    }

    private fun handle(i: Intent?) {
        if (i == null) return
        if (i.action == Intent.ACTION_SEND && i.type == "text/plain") {
            val subject = i.getStringExtra(Intent.EXTRA_SUBJECT)
            val text = i.getStringExtra(Intent.EXTRA_TEXT)
            sharedText.value = listOfNotNull(subject, text).joinToString("\n").ifBlank { null }
        }
        if (i.action == Intent.ACTION_SEND && i.type?.startsWith("image/") == true) {
            @Suppress("DEPRECATION")
            sharedImage.value = i.getParcelableExtra(Intent.EXTRA_STREAM)
        }
        val card = i.getIntExtra(Notifier.EXTRA_CARD, -1)
        if (card > 0) { openCard.value = card; return }
        val ev = i.getIntExtra(Notifier.EXTRA_EVENT, -1)
        if (ev > 0) openEvent.value = ev
    }
}
