package com.yingyue.app.ui

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigation.NavHostController
import com.yingyue.app.ConfirmReplyReq
import com.yingyue.app.EventAction
import com.yingyue.app.EventFull
import com.yingyue.app.FIELD_NAMES
import com.yingyue.app.JobPatch
import com.yingyue.app.Net
import com.yingyue.app.Store
import com.yingyue.app.T
import com.yingyue.app.friendly
import kotlinx.coroutines.launch
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

private val INPUT_FMT = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")

/** "2026-12-09 10:00" → 带时区的 ISO 字符串；格式不对返回 null */
fun parseInput(s: String): String? = runCatching {
    LocalDateTime.parse(s.trim(), INPUT_FMT).atZone(T.zone).toOffsetDateTime().toString()
}.getOrNull()

fun toInput(iso: String?): String = T.parse(iso)?.atZoneSameInstant(T.zone)?.format(INPUT_FMT) ?: ""

@Composable
fun EventScreen(nav: NavHostController, store: Store, id: Int) {
    val api = Net.api(store)
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val s = rememberLoad(key = id, cached = store.load("event_$id", EventFull.serializer()),
        onLoaded = { store.save("event_$id", EventFull.serializer(), it) }) { api.event(id) }
    var linkWarn by remember { mutableStateOf<String?>(null) }
    var help by remember { mutableStateOf(false) }
    var helpMsg by remember { mutableStateOf<String?>(null) }
    var editing by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<String?>(null) }
    fun act(a: EventAction) = scope.launch {
        try { s.data = api.patchEvent(id, a) } catch (e: Exception) { err = e.friendly() }
    }
    Scaffold(topBar = { BackBar(nav, "事项") }) { pad ->
        Column(Modifier.padding(pad)) {
            LoadBox(s) { e ->
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
                    EventHero(e)
                    err?.let { ErrorBar(it) { err = null } }
                    e.cards.filter { it.state == "pending" }.forEach { c -> CardRow(c) { nav.navigate("card/${c.id}") } }
                    if (e.awaiting_new) Banner("等待新安排", "原定时间已作废，招聘方会另行通知新时间" +
                        (e.followup_at?.let { "；${T.full(it)} 仍无消息时助手会帮你追问" } ?: ""), Amber, AmberBg) {}
                    else if (e.reschedule_requested_at != null) Banner("已申请改期", "等待招聘方答复" +
                        (e.followup_at?.let { "；${T.full(it)} 仍无消息时助手会帮你追问" } ?: ""), Amber, AmberBg) {}
                    helpMsg?.let { Banner("助手", it, Brand, Color(0xFFE3EFF8)) { helpMsg = null } }
                    e.agent.firstOrNull { it.state == "done" && it.summary != null }?.let { a ->
                        if (helpMsg == null) Banner("助手处理结果", a.summary!!, Brand, Color(0xFFE3EFF8)) {}
                    }
                    e.conflicts.forEach { c ->
                        Banner(if (c.kind == "clash") "与另一场安排时间重叠" else "与另一场安排相隔不到 30 分钟",
                            "${c.other.company} ${c.other.name} · ${T.full(c.other.start_at)}", Red, RedBg) { nav.navigate("event/${c.other.id}") }
                    }
                    if (e.status == "待确认" && e.confirm_deadline != null)
                        GoConfirmCard(e, onLink = { linkWarn = it }, onConfirmed = { act(EventAction(confirmed = true)) },
                            onSend = { body ->
                                scope.launch {
                                    try {
                                        val c = api.confirmReply(id, ConfirmReplyReq(body = body))
                                        nav.navigate("card/${c.id}")
                                    } catch (ex: Exception) { err = ex.friendly() }
                                }
                            }, onCard = { nav.navigate("card/$it") })
                    SectionTitle("详情", "点「原文」查看依据")
                    Panel(padding = 6.dp) {
                    Field(e, "start_at", "开始时间", T.full(e.start_at).takeIf { e.start_at != null })
                    if (e.previous_start != null) Field(e, "previous", "原定时间", T.full(e.previous_start) + "（已改期）")
                    Field(e, "latest_entry_at", "最晚入场", e.latest_entry_at?.let { T.full(it) })
                    Field(e, "end_at", "结束 / 完成截止", e.end_at?.let { T.full(it) })
                    Field(e, "confirm_deadline", "确认截止", e.confirm_deadline?.let { T.full(it) })
                    Field(e, "confirm_method", "确认方式", e.confirm_method)
                    Field(e, "location", "地点 / 链接", e.location)
                    Field(e, "reschedule_rule", "改期规则", e.reschedule_rule ?: "原文没有写明（规则不明）")
                    Field(e, "contact", "联系渠道", e.contact)
                    if (e.prep_items.isNotEmpty()) Field(e, "prep_items", "准备事项", e.prep_items.joinToString("；"))
                    }
                    Row(Modifier.padding(horizontal = 16.dp, vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton({ editing = true }) { Text("修正时间") }
                        OutlinedButton({ help = true }) { Text("让助手帮忙") }
                        if (e.confirmed) OutlinedButton({ act(EventAction(confirmed = false)) }) { Text("取消“已确认”") }
                        else if (e.confirm_method == null || e.confirm_deadline == null)
                            OutlinedButton({ act(EventAction(confirmed = true)) }) { Text("标记已确认参加") }
                    }
                    if (e.notices.isNotEmpty()) {
                        SectionTitle("来源通知", "点开查看原文")
                        Panel(padding = 4.dp) {
                        e.notices.forEach { n ->
                            Row(Modifier.fillMaxWidth().clickable { nav.navigate("notice/${n.id}") }.padding(horizontal = 16.dp, vertical = 8.dp)) {
                                Tag(when { n.source == "share" -> "分享"; n.folder == "junk" -> "垃圾邮件"; else -> "邮件" })
                                Spacer(Modifier.width(8.dp))
                                Text(n.subject ?: "", maxLines = 1, fontSize = 14.sp, modifier = Modifier.weight(1f))
                                Text(T.full(n.received_at), fontSize = 12.sp, color = Grey)
                            }
                        }
                        }
                    }
                    if (e.changes.isNotEmpty()) {
                        SectionTitle("变更记录")
                        Panel {
                            e.changes.forEachIndexed { i, c ->
                                Row {
                                    Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.width(14.dp)) {
                                        Box(Modifier.padding(top = 4.dp).size(8.dp).clip(androidx.compose.foundation.shape.CircleShape)
                                            .background(if (c.by == "student") Brand else BarLight))
                                        if (i < e.changes.size - 1) Box(Modifier.width(2.dp).height(30.dp).background(MaterialTheme.colorScheme.surfaceVariant))
                                    }
                                    Spacer(Modifier.width(8.dp))
                                    Column(Modifier.padding(bottom = 8.dp)) {
                                        Text("${FIELD_NAMES[c.field] ?: c.field}：${c.old ?: "（空）"} → ${c.new ?: "（空）"}", fontSize = 13.sp)
                                        Text("${T.full(c.at)} · ${if (c.by == "student") "你修改" else "来自通知"}", fontSize = 11.sp, color = Grey)
                                    }
                                }
                            }
                        }
                    }
                }
                if (editing) TimeDialog(toInput(e.start_at), { editing = false }) { iso -> editing = false; act(EventAction(start_at = iso)) }
                if (help) HelpDialog(store, e.id) { r -> help = false; if (r != null) { helpMsg = r; s.refresh() } }
            }
        }
    }
    linkWarn?.let { url -> OpenLinkDialog(nav, id, s.data?.stage, url) { linkWarn = null } }
}

/** 打开确认链接前的提示：笔试、测评链接可能开始计时；默认在内置浏览器中打开（02 §2.3.8） */
@Composable
fun OpenLinkDialog(nav: NavHostController, eventId: Int, stage: String?, url: String, dismiss: () -> Unit) {
    val ctx = LocalContext.current
    val test = stage in listOf("笔试", "测评")
    AlertDialog(onDismissRequest = dismiss,
        title = { Text("打开确认链接") },
        text = { Text((if (test) "这是笔试/测评相关链接，打开后可能开始计时，请确认时间合适再打开。\n\n" else "") +
            "链接将在应约内置浏览器中打开，由你自己完成确认；应约不会代你点击。完成后可点右上角“读取结果”，经你同意后读取页面上的结果写回事项。\n\n$url") },
        confirmButton = { TextButton({
            dismiss()
            nav.navigate("web/$eventId?url=" + Uri.encode(url))
        }) { Text("打开") } },
        dismissButton = { TextButton({
            dismiss()
            runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
        }) { Text("用系统浏览器") } })
}

/** 去确认卡（02 §2.2.2）：截止倒计时、打开确认链接；需要回复邮件的，直接显示拟好的回复，一键生成发信确认卡片 */
@Composable
fun GoConfirmCard(e: EventFull, onLink: (String) -> Unit, onConfirmed: () -> Unit, onSend: (String) -> Unit,
                  onCard: (Int) -> Unit) {
    val ctx = LocalContext.current
    val draft = e.confirm_draft
    var body by remember(draft?.body) { mutableStateOf(draft?.body ?: "") }
    var editing by remember { mutableStateOf(false) }
    val pending = e.cards.firstOrNull { it.state == "pending" && it.kind == "send_email" && it.payload.purpose == "confirm" }
    val (amberFg, amberBg) = soft(Amber, AmberBg)
    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), shape = RoundedCornerShape(22.dp),
        colors = CardDefaults.cardColors(containerColor = amberBg)) {
        Column(Modifier.padding(16.dp)) {
            Text("去确认 · ${T.left(e.confirm_deadline)}", color = amberFg, fontWeight = FontWeight.Bold, fontSize = 16.sp)
            Text("截止 ${T.full(e.confirm_deadline)}，方式：${e.confirm_method ?: "见原文"}", fontSize = 13.sp)
            if (draft != null) {
                Spacer(Modifier.height(8.dp))
                Text("拟好的确认回复", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                Text("收件人 ${draft.to}\n主题 ${draft.subject}", fontSize = 12.sp, color = Grey)
                if (editing) OutlinedTextField(body, { body = it }, modifier = Modifier.fillMaxWidth(), textStyle = MaterialTheme.typography.bodySmall)
                else Text(body, fontSize = 13.sp, lineHeight = 19.sp,
                    modifier = Modifier.fillMaxWidth().padding(top = 4.dp).clip(RoundedCornerShape(12.dp))
                        .background(Paper).padding(8.dp))
                val gap = tools_placeholder(body)
                if (gap != null) Text("还有要补的内容：$gap。点「修改」直接写上" +
                    (if (gap.contains("署名")) "，或在「设置」里填写署名，以后自动带上" else ""), fontSize = 12.sp, color = Red)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 8.dp)) {
                e.confirm_url?.let { url -> Button({ onLink(url) }) { Text("打开确认链接") } }
                if (draft != null) {
                    if (pending != null) Button({ onCard(pending.id) }) { Text("查看待发送的回复") }
                    else Button({ onSend(body) }, enabled = tools_placeholder(body) == null) { Text("用这封回复确认") }
                    TextButton({ editing = !editing }) { Text(if (editing) "完成" else "修改") }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (draft != null) TextButton({
                    val cm = ctx.getSystemService(android.content.ClipboardManager::class.java)
                    cm.setPrimaryClip(android.content.ClipData.newPlainText("确认回复", body))
                }) { Text("复制正文", fontSize = 13.sp) }
                TextButton(onConfirmed) { Text("我已自己确认", fontSize = 13.sp) }
            }
            if (draft != null) Text("点「用这封回复确认」后会先显示发信确认卡片，你同意后才以你的邮箱发出。", fontSize = 11.sp, color = Grey)
        }
    }
}

/** 与云端 tools.placeholder 一致：【请补充…】或未署名 */
fun tools_placeholder(body: String): String? =
    Regex("（请在此署名）|[【\\[（(][^】\\]）)]{0,20}(请补充|请填写|待补充|填写)[^】\\]）)]{0,30}[】\\]）)]").find(body)?.value

/** 事项页顶部：墨蓝底，公司、环节、时间、倒计时一目了然 */
@Composable
fun EventHero(e: EventFull) {
    val bg = if (isDark()) HeroDark else Ink
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp).clip(RoundedCornerShape(24.dp)).background(bg).padding(18.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(e.name, color = Color(0xFF9FC3DE), fontSize = 13.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
            HeroTag(e.status)
            if (e.job_type != "未分类") HeroTag(e.job_type)
        }
        Text(e.company, color = Color.White, fontSize = 24.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 2.dp))
        e.position?.let { Text(it, color = Color(0xFFB9CCDB), fontSize = 13.sp) }
        Row(Modifier.fillMaxWidth().padding(top = 14.dp), verticalAlignment = Alignment.Bottom) {
            Column(Modifier.weight(1f)) {
                Text(if (e.start_at != null) "开始" else if (e.end_at != null) "完成截止" else "时间", color = Color(0xFF9FC3DE), fontSize = 11.sp)
                Text(T.full(e.start_at ?: e.end_at), color = Color.White, fontSize = 20.sp, fontWeight = FontWeight.Bold)
            }
            val t = e.start_at ?: e.end_at
            if (t != null && T.left(t) != "已截止") Text(T.left(t).removePrefix("还剩 ") + " 后", color = Color.White, fontSize = 15.sp, fontWeight = FontWeight.Bold)
        }
        Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            HeroTag("把握：${e.confidence}")
            if (e.confirmed) HeroTag("已确认参加")
            e.location?.let { HeroTag(it.take(14)) }
        }
    }
}

@Composable
private fun HeroTag(text: String) {
    Text(text, color = Color.White, fontSize = 11.sp, maxLines = 1,
        modifier = Modifier.clip(RoundedCornerShape(8.dp)).background(Color.White.copy(alpha = 0.14f)).padding(horizontal = 8.dp, vertical = 3.dp))
}

@Composable
fun Field(e: EventFull, key: String, name: String, value: String?) {
    if (value == null) return
    var open by remember { mutableStateOf(false) }
    val ev = e.evidence[key]
    val flags = e.flags[key].orEmpty()
    val warn = flags.isNotEmpty()
    Column(Modifier.fillMaxWidth().clickable(enabled = ev != null) { open = !open }
        .padding(horizontal = 16.dp, vertical = 6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(name, fontSize = 12.sp, color = Grey, modifier = Modifier.width(96.dp))
            Text(value, fontSize = 15.sp, modifier = Modifier.weight(1f).then(
                if (warn) Modifier.clip(RoundedCornerShape(6.dp)).background(soft(Amber, AmberBg).second).padding(horizontal = 4.dp) else Modifier))
            if (ev != null) Text(if (open) "收起" else "原文", fontSize = 11.sp, color = Brand)
        }
        if (warn) Text(flags.joinToString("、") { flagText(it) }, fontSize = 11.sp, color = Amber, modifier = Modifier.padding(start = 96.dp))
        if (open && ev != null) Text("“$ev”", fontSize = 13.sp, color = Grey,
            modifier = Modifier.padding(start = 96.dp, top = 2.dp).clip(RoundedCornerShape(4.dp))
                .background(MaterialTheme.colorScheme.surfaceVariant).padding(6.dp))
    }
}

fun flagText(f: String) = when (f) {
    "推算得出" -> "由星期或“明天”推算得出，请核对"
    "修正年份" -> "原文没写年份，已按收件时间推断"
    "只有日期" -> "原文只写了日期，没写钟点"
    "缺日期" -> "原文只写了钟点，没写日期"
    "星期不符" -> "日期和星期对不上"
    "日期不存在" -> "日期不存在"
    "截止晚于开始" -> "确认截止晚于开始时间"
    else -> f
}

@Composable
fun TimeDialog(initial: String, dismiss: () -> Unit, title: String = "修正开始时间", note: String = "修改会记入变更记录，提醒按新时间重排。", ok: (String) -> Unit) {
    var text by remember { mutableStateOf(initial.ifBlank { T.today().toString() + " 10:00" }) }
    val iso = parseInput(text)
    AlertDialog(onDismissRequest = dismiss, title = { Text(title) },
        text = {
            Column {
                OutlinedTextField(text, { text = it }, label = { Text("格式：2026-12-09 10:00") }, singleLine = true,
                    isError = iso == null)
                Text(note, fontSize = 12.sp, color = Grey)
            }
        },
        confirmButton = { TextButton({ iso?.let(ok) }, enabled = iso != null) { Text("保存") } },
        dismissButton = { TextButton(dismiss) { Text("取消") } })
}

@Composable
fun JobScreen(nav: NavHostController, store: Store, id: Int) {
    val api = Net.api(store)
    val scope = rememberCoroutineScope()
    val s = rememberLoad(key = id) { api.job(id) }
    Scaffold(topBar = { BackBar(nav, "岗位") }) { pad ->
        Column(Modifier.padding(pad)) {
            LoadBox(s) { j ->
                LazyColumn {
                    item {
                        Column(Modifier.fillMaxWidth().padding(16.dp).clip(RoundedCornerShape(22.dp)).background(Paper).padding(16.dp)) {
                            Text(j.company, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                            j.position?.let { Text(it, color = Grey) }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier.padding(top = 8.dp)) {
                                Text("类型", fontSize = 12.sp, color = Grey)
                                listOf("校招", "实习", "未分类").forEach { t ->
                                    androidx.compose.material3.FilterChip(j.job_type == t, {
                                        scope.launch { runCatching { api.patchJob(id, JobPatch(t)) }; s.refresh() }
                                    }, label = { Text(t) })
                                }
                            }
                        }
                    }
                    item { SectionTitle("招聘流程", if (j.walked > 0) "已走 ${j.walked} 步" else "") }
                    item { StepTimeline(j) { nav.navigate("event/$it") } }
                    item { SectionTitle("全部通知", "${j.notices.size} 条") }
                    items(j.notices) { n ->
                        Row(Modifier.fillMaxWidth().clickable { nav.navigate("notice/${n.id}") }.padding(horizontal = 16.dp, vertical = 8.dp)) {
                            Text(n.subject ?: "", maxLines = 1, fontSize = 14.sp, modifier = Modifier.weight(1f))
                            Text(T.full(n.received_at), fontSize = 12.sp, color = Grey)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun NoticeScreen(nav: NavHostController, store: Store, id: Int) {
    val api = Net.api(store)
    val s = rememberLoad(key = id) { api.notice(id) }
    Scaffold(topBar = { BackBar(nav, "通知原文") }) { pad ->
        Column(Modifier.padding(pad)) {
            LoadBox(s) { n ->
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)
                    .clip(RoundedCornerShape(22.dp)).background(Paper).padding(16.dp)) {
                    Text(n.subject ?: "（无主题）", fontWeight = FontWeight.Bold, fontSize = 18.sp)
                    Text("${n.sender ?: "学生分享导入"} · ${T.full(n.received_at)}", fontSize = 12.sp, color = Grey)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(vertical = 6.dp)) {
                        Tag(when { n.source == "share" -> "分享导入"; n.folder == "junk" -> "来自垃圾邮件"; else -> "收件箱" },
                            if (n.folder == "junk") Red else Brand)
                        Tag("判断：" + when {
                            n.relevance_by == null -> "处理中"
                            n.relevance_by == "llm" -> "大模型"
                            n.relevance_by == "share" -> "学生导入"
                            else -> "规则"
                        }, Grey)
                    }
                    n.relevance_reason?.let { Text("依据：$it", fontSize = 12.sp, color = Grey) }
                    HorizontalDivider(Modifier.padding(vertical = 8.dp))
                    SelectionContainer { Text(n.body ?: "（正文未保存：判为与求职无关）", fontSize = 14.sp, lineHeight = 21.sp) }
                    n.event_id?.let { eid ->
                        Spacer(Modifier.height(12.dp))
                        OutlinedButton({ nav.navigate("event/$eid") }) { Text("查看对应事项") }
                    }
                }
            }
        }
    }
}
