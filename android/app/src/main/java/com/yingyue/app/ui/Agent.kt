package com.yingyue.app.ui

import android.annotation.SuppressLint
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.navigation.NavHostController
import com.yingyue.app.Approve
import com.yingyue.app.CardAnswer
import com.yingyue.app.CardItem
import com.yingyue.app.CardSide
import com.yingyue.app.HelpReq
import com.yingyue.app.Net
import com.yingyue.app.PageReq
import com.yingyue.app.Store
import com.yingyue.app.T
import com.yingyue.app.friendly
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonPrimitive

/** 卡片在列表里的一行（今日页"等你决定"、事项页）。 */
@Composable
fun CardRow(c: CardItem, onClick: () -> Unit) {
    val (fg, bg) = if (c.kind == "send_email") soft(Red, RedBg) else soft(Amber, AmberBg)
    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).clickable(onClick = onClick),
        shape = RoundedCornerShape(18.dp), colors = CardDefaults.cardColors(containerColor = bg)) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Tag(when (c.kind) { "send_email" -> "待你确认发送"; "ask" -> "助手提问"; else -> "需要你选择" }, fg, fg.copy(alpha = 0.14f))
                Text(c.title, fontWeight = FontWeight.SemiBold, maxLines = 1, modifier = Modifier.weight(1f))
            }
            if (c.payload.summary.isNotBlank()) Text(c.payload.summary, fontSize = 13.sp, maxLines = 2, modifier = Modifier.padding(top = 4.dp))
            c.deadline?.let { Text("请在 ${T.full(it)} 前处理 · ${T.left(it)}", fontSize = 12.sp, color = fg, modifier = Modifier.padding(top = 2.dp)) }
        }
    }
}

/** 卡片页：方案卡（options）、提问（ask）、确认卡片（send_email），02 §2.2.2。 */
@Composable
fun CardScreen(nav: NavHostController, store: Store, id: Int) {
    val api = Net.api(store)
    val scope = rememberCoroutineScope()
    val s = rememberLoad(key = id) { api.card(id) }
    var busy by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<String?>(null) }
    var done by remember { mutableStateOf<String?>(null) }
    fun run(block: suspend () -> Unit) = scope.launch {
        busy = true; err = null
        try { block() } catch (e: Exception) { err = e.friendly() }
        busy = false
    }
    Scaffold(topBar = { BackBar(nav, "需要你决定") }) { pad ->
        Column(Modifier.padding(pad)) {
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            LoadBox(s) { c ->
                Column(Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()).padding(16.dp)) {
                    Text(c.title, fontSize = 22.sp, fontWeight = FontWeight.Bold)
                    c.deadline?.let { Text("截止 ${T.full(it)} · ${T.left(it)}", color = Red, fontSize = 13.sp) }
                    if (c.payload.summary.isNotBlank()) Text(c.payload.summary, fontSize = 14.sp, lineHeight = 21.sp,
                        modifier = Modifier.padding(vertical = 8.dp))
                    err?.let { Text(it, color = Red, fontSize = 13.sp) }
                    done?.let { Text(it, color = Brand, fontSize = 14.sp, modifier = Modifier.padding(vertical = 6.dp)) }
                    if (c.state != "pending") {
                        Text("这张卡片已处理：" + (c.result ?: stateText(c.state)), color = Grey, modifier = Modifier.padding(vertical = 8.dp))
                    }
                    when (c.kind) {
                        "options" -> OptionsCard(c, enabled = c.state == "pending" && !busy) { key ->
                            run { s.data = api.answer(c.id, CardAnswer(choice = key)); done = "已选择，助手正在继续处理，稍后在事项页查看结果" }
                        }
                        "ask" -> AskCard(c, enabled = c.state == "pending" && !busy) { text ->
                            run { s.data = api.answer(c.id, CardAnswer(text = text)); done = "已回答，助手正在继续处理" }
                        }
                        "send_email" -> SendCard(c, enabled = c.state == "pending" && !busy,
                            onApprove = { subject, body ->
                                run {
                                    val r = api.approve(c.id, Approve(subject, body))
                                    if (r.sent) {
                                        s.data = r.card
                                        done = if (r.simulated) "演示数据：已记录为发送（未真实发出）" else "已发送"
                                        delay(1500); nav.popBackStack()
                                    } else nav.navigate("card/${r.card.id}") { popUpTo("card/${c.id}") { inclusive = true } }
                                }
                            },
                            onReject = { run { s.data = api.reject(c.id); done = "已取消，不会发送" } })
                    }
                    c.event?.let { e ->
                        TextButton({ nav.navigate("event/${e.id}") }) { Text("查看事项：${e.company} ${e.stage}") }
                    }
                }
            }
        }
    }
}

fun stateText(s: String) = when (s) {
    "answered" -> "已回应"; "approved" -> "已同意"; "rejected" -> "已拒绝"; "expired" -> "已过期"; "sent" -> "已发送"
    "failed" -> "发送失败"; else -> s
}

@Composable
private fun SideBox(sd: CardSide, modifier: Modifier) {
    Column(modifier.clip(RoundedCornerShape(16.dp)).background(Paper).padding(12.dp)) {
        Text("${sd.company} ${sd.stage}", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
        sd.start?.let { Text(it, fontSize = 13.sp) }
        sd.end?.let { Text("至 $it", fontSize = 12.sp, color = Grey) }
        sd.confirm_deadline?.let { Text("确认截止 $it", fontSize = 12.sp, color = Red) }
        Spacer(Modifier.height(4.dp))
        Text("改期规则", fontSize = 11.sp, color = Grey)
        Text(sd.reschedule_rule ?: "规则不明", fontSize = 12.sp, color = if (sd.reschedule_rule == null || sd.reschedule_rule == "规则不明") Amber else Color.Unspecified)
        Text("联系渠道", fontSize = 11.sp, color = Grey)
        Text(sd.contact ?: "未写", fontSize = 12.sp)
    }
}

@Composable
private fun OptionsCard(c: CardItem, enabled: Boolean, choose: (String) -> Unit) {
    if (c.payload.sides.isNotEmpty()) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
            c.payload.sides.forEach { SideBox(it, Modifier.weight(1f)) }
        }
    }
    SectionTitle("可选方案")
    c.payload.options.forEach { o ->
        Card(Modifier.fillMaxWidth().padding(vertical = 4.dp).clickable(enabled = enabled) { choose(o.key) },
            shape = RoundedCornerShape(18.dp), colors = CardDefaults.cardColors(containerColor = Paper)) {
            Column(Modifier.padding(14.dp)) {
                Text(o.label, fontWeight = FontWeight.SemiBold, color = if (enabled) Brand else Grey)
                if (o.detail.isNotBlank()) Text(o.detail, fontSize = 13.sp, color = Grey, lineHeight = 19.sp)
            }
        }
    }
    Text("选择后助手会继续：需要发邮件时，会先把拟好的内容交给你确认。", fontSize = 12.sp, color = Grey, modifier = Modifier.padding(top = 6.dp))
}

@Composable
private fun AskCard(c: CardItem, enabled: Boolean, send: (String) -> Unit) {
    var text by remember { mutableStateOf("") }
    OutlinedTextField(text, { text = it }, label = { Text("你的回答") }, enabled = enabled,
        modifier = Modifier.fillMaxWidth().height(140.dp))
    Button({ send(text.trim()) }, enabled = enabled && text.isNotBlank(), modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) { Text("回答") }
}

@Composable
private fun SendCard(c: CardItem, enabled: Boolean, onApprove: (String?, String?) -> Unit, onReject: () -> Unit) {
    val p = c.payload
    var editing by remember { mutableStateOf(false) }
    var subject by remember(c.id) { mutableStateOf(p.subject ?: "") }
    var body by remember(c.id) { mutableStateOf(p.body ?: "") }
    var confirm by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(Paper).padding(16.dp)) {
        Text("收件人", fontSize = 11.sp, color = Grey); Text(p.to ?: "", fontSize = 14.sp)
        Spacer(Modifier.height(6.dp))
        if (editing) {
            OutlinedTextField(subject, { subject = it }, label = { Text("主题") }, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(body, { body = it }, label = { Text("正文") }, modifier = Modifier.fillMaxWidth().height(280.dp).padding(top = 6.dp))
        } else {
            Text("主题", fontSize = 11.sp, color = Grey); Text(subject, fontSize = 14.sp)
            Spacer(Modifier.height(6.dp))
            Text("正文", fontSize = 11.sp, color = Grey); Text(body, fontSize = 14.sp, lineHeight = 21.sp)
        }
    }
    Text("将以你绑定的邮箱发出，发送后无法撤回。", color = Red, fontSize = 12.sp, modifier = Modifier.padding(vertical = 6.dp))
    if (enabled) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button({ confirm = true }, modifier = Modifier.weight(1f)) { Text(if (editing) "用修改后的内容" else "同意") }
        OutlinedButton({ editing = !editing }, modifier = Modifier.weight(1f)) { Text(if (editing) "收起" else "修改") }
        OutlinedButton(onReject, modifier = Modifier.weight(1f), colors = ButtonDefaults.outlinedButtonColors(contentColor = Red)) { Text("取消") }
    }
    if (confirm) {
        val edited = subject != (p.subject ?: "") || body != (p.body ?: "")
        AlertDialog(onDismissRequest = { confirm = false },
            title = { Text(if (edited) "确认修改后的内容" else "确认发送") },
            text = { Text(if (edited) "修改后会生成一张新的确认卡片，再确认一次才会发送。" else "发给 ${p.to}，发送后无法撤回。") },
            confirmButton = { TextButton({ confirm = false; if (edited) onApprove(subject, body) else onApprove(null, null) }) { Text(if (edited) "生成新卡片" else "发送") } },
            dismissButton = { TextButton({ confirm = false }) { Text("再看看") } })
    }
}

/** 学生主动求助：把情况告诉助手，唤起智能体。 */
@Composable
fun HelpDialog(store: Store, eventId: Int, close: (String?) -> Unit) {
    val api = Net.api(store)
    val scope = rememberCoroutineScope()
    var text by remember { mutableStateOf("") }
    var state by remember { mutableStateOf<String?>(null) }
    AlertDialog(onDismissRequest = { close(null) },
        title = { Text("让助手帮忙") },
        text = {
            Column {
                Text("说说你遇到的情况，比如“这场面试想改到下周”“帮我写封确认参加的回复”。需要发邮件时，助手会先把内容交给你确认。",
                    fontSize = 13.sp, color = Grey)
                OutlinedTextField(text, { text = it }, modifier = Modifier.fillMaxWidth().height(120.dp).padding(top = 8.dp))
                state?.let { Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 8.dp)) {
                    if (it.endsWith("…")) { CircularProgressIndicator(Modifier.height(16.dp).width(16.dp), strokeWidth = 2.dp); Spacer(Modifier.width(8.dp)) }
                    Text(it, fontSize = 13.sp)
                } }
            }
        },
        confirmButton = {
            TextButton({
                state = "助手处理中…"
                scope.launch {
                    try {
                        val r = api.help(eventId, HelpReq(text.trim()))
                        repeat(40) {
                            delay(1500)
                            val st = api.run(r.id)
                            when (st.state) {
                                "done" -> { close(st.summary ?: "已处理"); return@launch }
                                "waiting" -> { close("助手给你发了一张卡片，请在下方查看"); return@launch }
                                "stopped", "failed" -> { close(st.state_text + (st.reason?.let { "（$it）" } ?: "")); return@launch }
                            }
                        }
                        close("助手还在处理，稍后刷新查看")
                    } catch (e: Exception) { state = e.friendly() }
                }
            }, enabled = text.trim().length >= 2 && state == null) { Text("发送") }
        },
        dismissButton = { TextButton({ close(null) }) { Text("取消") } })
}

/** 内置浏览器（02 §2.3.8）：学生自己完成确认；点"读取结果"并同意后，只上传页面可见文字。不读 Cookie、不保存表单。 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun WebScreen(nav: NavHostController, store: Store, url: String, eventId: Int) {
    val api = Net.api(store)
    val scope = rememberCoroutineScope()
    var web by remember { mutableStateOf<WebView?>(null) }
    var ask by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    Scaffold(topBar = { BackBar(nav, "招聘页面") { TextButton({ ask = true }, enabled = !busy) { Text("读取结果") } } }) { pad ->
        Column(Modifier.padding(pad)) {
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            result?.let { Text(it, fontSize = 13.sp, color = Brand, modifier = Modifier.fillMaxWidth().background(Color(0xFFE6F1ED)).padding(10.dp)) }
            AndroidView(factory = { ctx ->
                WebView(ctx).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    @Suppress("DEPRECATION")
                    settings.saveFormData = false
                    webViewClient = WebViewClient()
                    loadUrl(url)
                    web = this
                }
            }, modifier = Modifier.fillMaxSize())
        }
    }
    if (ask) AlertDialog(onDismissRequest = { ask = false },
        title = { Text("读取页面结果") },
        text = { Text("将把当前页面上的可见文字上传到云端识别（比如“预约成功”“已选择 12月9日 10:00”），并写回事项。不会上传账号密码、Cookie 或表单内容。") },
        confirmButton = { TextButton({
            ask = false; busy = true
            web?.evaluateJavascript("(function(){return document.body ? document.body.innerText : ''})()") { raw ->
                val text = runCatching { Json.parseToJsonElement(raw).jsonPrimitive.content }.getOrDefault("")
                scope.launch {
                    try {
                        val r = api.readPage(eventId, PageReq(web?.url ?: url, text.take(20000)))
                        result = r.summary + if (r.changed.isNotEmpty()) "（已更新：${r.changed.joinToString("、")}）" else "（事项没有变化）"
                    } catch (e: Exception) { result = e.friendly() }
                    busy = false
                }
            }
        }) { Text("同意并读取") } },
        dismissButton = { TextButton({ ask = false }) { Text("取消") } })
}
