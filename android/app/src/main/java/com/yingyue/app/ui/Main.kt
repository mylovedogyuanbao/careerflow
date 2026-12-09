package com.yingyue.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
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
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigation.NavHostController
import com.yingyue.app.ConflictPair
import com.yingyue.app.EventAction
import com.yingyue.app.EventBrief
import com.yingyue.app.Job
import com.yingyue.app.Net
import com.yingyue.app.Notifier
import com.yingyue.app.Store
import com.yingyue.app.T
import com.yingyue.app.Today
import com.yingyue.app.label
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.builtins.ListSerializer
import java.time.LocalDate
import java.time.YearMonth

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TodayScreen(nav: NavHostController, store: Store) {
    val ctx = LocalContext.current
    val api = Net.api(store)
    val scope = rememberCoroutineScope()
    val s = rememberLoad(cached = store.load("today", Today.serializer()), onLoaded = { store.save("today", Today.serializer(), it) }) {
        runCatching { Notifier.pull(ctx) }
        api.today()
    }
    var link by remember { mutableStateOf<Pair<EventBrief, String>?>(null) }
    link?.let { (e, url) -> OpenLinkDialog(nav, e.id, e.stage, url) { link = null } }
    Box(Modifier.fillMaxSize()) {
        PullToRefreshBox(isRefreshing = s.loading && s.data != null, onRefresh = {
            scope.launch {
                runCatching { api.syncNow() }
                s.refresh()
                delay(8000)  // 邮箱同步一轮需要几秒，稍后再刷新一次
                s.refresh()
            }
        }) {
            LoadBox(s) { d ->
                LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 96.dp)) {
                    item {
                        val date = LocalDate.parse(d.date)
                        if (Warm) WarmHeader("${date.monthValue}月${date.dayOfMonth}日 ${T.weekday(date)} · ${greeting()}", d.today.count { it.status != "已取消" })
                        else PageHeader("${date.monthValue}月${date.dayOfMonth}日 ${T.weekday(date)}", "今天的节奏")
                    }
                    if (Warm) {
                        nextEvent(d)?.let { e -> item { WarmNextCard(e) { nav.navigate("event/${e.id}") } } }
                        item { SectionTitle("需要你看一眼") }
                        item {
                            val first = d.due_soon.firstOrNull()
                            val c = d.conflicts.firstOrNull()
                            LookTiles(d.due_soon.size, first?.let { "${it.company} · ${T.full(it.confirm_deadline)} 前" } ?: "暂时没有",
                                d.conflicts.size, c?.let { "${T.full(it.a.start_at)} 两件事" } ?: "没有冲突",
                                d.review_count, onConfirm = { first?.let { nav.navigate("event/${it.id}") } }, onReview = { nav.navigate("review") })
                        }
                        item { SectionTitle("今天") }
                        item { TodayAgenda(d.today, d.due_soon.filter { T.date(it.confirm_deadline) == T.today() }) { nav.navigate("event/$it") } }
                    } else if (Night) item {
                        Panel(padding = 12.dp) {
                            Text((if (d.today.isEmpty()) "今天空闲" else "今天 ${d.today.size} 件事") + " · 现在 " + java.time.LocalTime.now(T.zone).format(java.time.format.DateTimeFormatter.ofPattern("HH:mm")), fontSize = 13.sp, color = Grey)
                            val n = nextEvent(d)
                            DayDial(d.today, n) { n?.let { nav.navigate("event/${it.id}") } }
                        }
                    } else {
                        item {
                            val marks = dayMarks(d.today, d.due_soon)
                            Panel(padding = 16.dp) {
                                Row(Modifier.fillMaxWidth()) {
                                    Text("现在 ${java.time.LocalTime.now(T.zone).format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))}",
                                        fontSize = 13.sp, color = Grey, modifier = Modifier.weight(1f))
                                    Text(if (marks.isEmpty()) "今天空闲" else "今天 ${d.today.size} 项安排", fontSize = 13.sp,
                                        color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold)
                                }
                                DayCurve(marks)
                            }
                        }
                        nextEvent(d)?.let { e -> item { NextCard(e) { nav.navigate("event/${e.id}") } } }
                    }
                    if (!Warm) item {
                        val days = (0L until 7L).map { T.today().plusDays(it) }
                        val all = d.today + d.upcoming
                        val counts = days.map { day -> day to all.count { T.date(it.start_at) == day } }
                        val clash = d.conflicts.flatMap { listOf(T.date(it.a.start_at), T.date(it.b.start_at)) }.filterNotNull().toSet()
                        Panel {
                            Row(Modifier.fillMaxWidth()) {
                                Text(if (Night) "本周的忙碌程度" else "未来 7 天", fontSize = 13.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                                clash.minOrNull()?.let { Text("${it.monthValue}/${it.dayOfMonth} ${T.weekday(it)}有冲突", fontSize = 13.sp, color = Red) }
                            }
                            Spacer(Modifier.height(8.dp))
                            if (Night) WeekRings(counts, clash) else WeekBars(counts, clash)
                        }
                    }
                    if (!Warm) item {
                        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            StatChip("${d.due_soon.size} 项待确认", Amber, AmberBg, Modifier.weight(1f))
                            StatChip("${d.conflicts.size} 处冲突", Red, RedBg, Modifier.weight(1f))
                            StatChip("${d.review_count} 条待核实", Color(0xFF2D4357), Color(0xFFE6EDF3), Modifier.weight(1f)) {
                                if (d.review_count > 0) nav.navigate("review")
                            }
                        }
                    }
                    if (d.cards.isNotEmpty()) {
                        item { SectionTitle("等你决定", "${d.cards.size} 件") }
                        items(d.cards) { c -> CardRow(c) { nav.navigate("card/${c.id}") } }
                    }
                    if (d.review_count > 0) item {
                        Banner("${d.review_count} 条通知需要你核实", "时间或归属拿不准，点这里逐条确认", Amber, AmberBg) { nav.navigate("review") }
                    }
                    if (d.conflicts.isNotEmpty()) {
                        item { SectionTitle("时间冲突", "${d.conflicts.size} 处") }
                        items(d.conflicts) { c -> ConflictCard(c) { nav.navigate("event/$it") } }
                    }
                    if (d.due_soon.isNotEmpty()) {
                        item { SectionTitle("去确认", "72 小时内截止") }
                        items(d.due_soon) { e ->
                            GoConfirmRow(e, onOpen = { nav.navigate("event/${e.id}") }, onLink = { link = e to it },
                                onConfirmed = {
                                    scope.launch {
                                        runCatching { api.patchEvent(e.id, EventAction(confirmed = true)) }
                                        s.refresh()
                                    }
                                })
                        }
                    }
                    item { SectionTitle("今天") }
                    if (d.today.isEmpty()) item { Empty("今天没有笔试面试安排") }
                    items(d.today) { e -> EventRow(e, showCountdown = true) { nav.navigate("event/${e.id}") } }
                    if (d.upcoming.isNotEmpty()) {
                        item { SectionTitle("未来 7 天") }
                        items(d.upcoming) { e -> EventRow(e, showCountdown = true) { nav.navigate("event/${e.id}") } }
                    }
                    if (d.new_notices.isNotEmpty()) {
                        item { SectionTitle("24 小时内新到的通知") }
                        items(d.new_notices) { n ->
                            Row(Modifier.fillMaxWidth().clickable { nav.navigate("notice/${n.id}") }.padding(horizontal = 16.dp, vertical = 8.dp)) {
                                Tag(when { n.source == "share" -> "分享"; n.folder == "junk" -> "垃圾邮件"; else -> "邮件" },
                                    if (n.folder == "junk") Red else Brand)
                                Spacer(Modifier.width(8.dp))
                                Text(n.subject ?: "", maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 14.sp, modifier = Modifier.weight(1f))
                                Text(T.hm(n.received_at), fontSize = 12.sp, color = Grey)
                            }
                        }
                    }
                    item { Spacer(Modifier.height(88.dp)) }
                }
            }
        }
        FloatingActionButton({ nav.navigate("import") }, modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
            containerColor = Brand, contentColor = OnBrand, shape = RoundedCornerShape(18.dp)) {
            Icon(Icons.Filled.Add, "导入通知")
        }
    }
}

/** 下一项：今天还没开始的第一项，没有则取未来 7 天的第一项 */
fun nextEvent(d: Today): EventBrief? {
    val now = java.time.OffsetDateTime.now(T.zone)
    return (d.today + d.upcoming).firstOrNull { e -> T.parse(e.start_at)?.isAfter(now) == true && e.status != "已取消" }
}

@Composable
fun NextCard(e: EventBrief, onClick: () -> Unit) {
    val start = T.parse(e.start_at)
    val left = start?.let { java.time.Duration.between(java.time.OffsetDateTime.now(T.zone), it) }
    val bg = if (isDark()) HeroDark else Ink
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clip(RoundedCornerShape(22.dp)).background(bg)
        .clickable(onClick = onClick).padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text("下一项", fontSize = 12.sp, color = Color(0xFF9FC3DE))
            Text("${T.full(e.start_at)} ${e.name}", fontSize = 19.sp, fontWeight = FontWeight.Bold, color = Color.White)
            Text(e.label() + (e.location?.let { " · $it" } ?: ""), fontSize = 12.sp, color = Color(0xFFB9CCDB),
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        left?.let { d ->
            Column(horizontalAlignment = Alignment.End) {
                val h = d.toHours()
                Text(if (h < 24) "${h}:${"%02d".format(d.toMinutes() % 60)}" else "${h / 24} 天",
                    fontSize = 28.sp, fontWeight = FontWeight.Bold, color = Color.White)
                Text("后开始", fontSize = 11.sp, color = Color(0xFF9FC3DE))
            }
        }
    }
}

@Composable
fun StatChip(text: String, fg0: Color, bg0: Color, modifier: Modifier = Modifier, onClick: (() -> Unit)? = null) {
    val (fg, bg) = soft(fg0, bg0)
    Text(text, color = fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1,
        modifier = modifier.clip(RoundedCornerShape(14.dp)).background(bg)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier).padding(horizontal = 10.dp, vertical = 10.dp))
}

@Composable
fun Banner(title: String, sub: String, fg0: Color, bg0: Color, onClick: () -> Unit) {
    val (fg, bg) = soft(fg0, bg0)
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clip(RoundedCornerShape(18.dp)).background(bg)
        .clickable(onClick = onClick).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(if (fg0 == Brand) Icons.Filled.CheckCircle else Icons.Filled.Warning, null, tint = fg)
        Spacer(Modifier.width(10.dp))
        Column {
            Text(title, color = fg, fontWeight = FontWeight.SemiBold)
            Text(sub, fontSize = 12.sp, color = fg.copy(alpha = 0.8f))
        }
    }
}

@Composable
fun ConflictCard(c: ConflictPair, open: (Int) -> Unit) {
    val (rf, rb) = soft(Red, RedBg)
    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp), shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = rb)) {
        Column(Modifier.padding(14.dp)) {
            Text(if (c.kind == "clash") "时间重叠" else "相隔不到 30 分钟", color = rf, fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
            listOf(c.a, c.b).forEach { e ->
                Row(Modifier.fillMaxWidth().clickable { open(e.id) }.padding(vertical = 4.dp)) {
                    Text("${e.label()} ${e.name}", modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(T.full(e.start_at), fontSize = 13.sp, color = Grey)
                }
            }
            Text("点开事项查看各自的改期规则和联系渠道", fontSize = 12.sp, color = Grey)
        }
    }
}

@Composable
fun JobsScreen(nav: NavHostController, store: Store) {
    val api = Net.api(store)
    val ser = ListSerializer(Job.serializer())
    val s = rememberLoad(cached = store.load("jobs", ser), onLoaded = { store.save("jobs", ser, it) }) { api.jobs() }
    var filter by remember { mutableStateOf("默认") }
    LoadBox(s) { jobs ->
        val shown = jobs.filter {
            when (filter) {
                "全部" -> true
                "默认" -> it.in_mode
                else -> it.job_type == filter
            }
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
            item {
                val active = jobs.count { it.result == null }
                val offers = jobs.count { it.result == "Offer" }
                if (Warm) PageHeader(jobsSummary(jobs), "一步一步来")
                else PageHeader("$active 个岗位进行中" + (if (offers > 0) " · $offers 个 Offer" else ""), "进度线")
            }
            item {
                Row(Modifier.padding(horizontal = 16.dp, vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("默认", "全部", "校招", "实习").forEach { f ->
                        FilterChip(filter == f, { filter = f }, label = { Text(if (f == "默认") "当前模式" else f) },
                            shape = RoundedCornerShape(12.dp))
                    }
                }
            }
            if (shown.isNotEmpty() && !Warm) {
                if (Night) {
                    item { Text("每个圆环是一个岗位，填满就是 Offer", fontSize = 12.sp, color = Grey, modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp)) }
                    item { Panel(padding = 8.dp) { JobRings(shown.take(8)) { nav.navigate("job/$it") } } }
                    item { SectionTitle("接下来") }
                    item { Panel(padding = 12.dp) { NextList(shown) { nav.navigate("job/$it") } } }
                } else {
                    item {
                        Panel {
                            Text("各阶段岗位数", fontSize = 13.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(bottom = 8.dp))
                            StageFunnel(shown)
                        }
                    }
                    item { Panel { JobTimeline(shown.take(8)) { nav.navigate("job/$it") } } }
                }
                item { SectionTitle("全部岗位", "${shown.size} 个") }
            }
            val hidden = jobs.size - shown.size
            if (shown.isEmpty()) item { Empty(if (jobs.isEmpty()) "还没有岗位。绑定邮箱或导入一条通知试试" else "这个分类下没有岗位") }
            if (Warm) items(shown) { j -> WarmJobCard(j) { nav.navigate("job/${j.id}") } }
            else items(shown) { j -> JobRow(j) { nav.navigate("job/${j.id}") } }
            if (filter == "默认" && hidden > 0) item {
                Text("另有 $hidden 个其他类型的岗位已归档，不推送普通提醒（切到“全部”查看）", fontSize = 12.sp, color = Grey,
                    modifier = Modifier.padding(16.dp))
            }
        }
    }
}

val STAGES = listOf("网申", "笔试", "测评", "面试", "体检", "Offer")

@Composable
fun JobRow(j: Job, onClick: () -> Unit) {
    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).clickable(onClick = onClick),
        shape = RoundedCornerShape(18.dp), colors = CardDefaults.cardColors(containerColor = Paper)) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(j.company, fontWeight = FontWeight.SemiBold)
                j.position?.let { Text(it, color = Grey, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false)) }
                Tag(j.job_type, if (j.job_type == "实习") Color(0xFF6A4BB0) else if (j.job_type == "校招") Brand else Grey)
                j.result?.let { Tag(it, Amber) }
            }
            // 这家公司实际走过的几步 + 下一步（各家步骤数不同，不画固定模板）
            StepChips(j)
            j.next?.let { e ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${e.name} · ${if (e.start_at != null) T.full(e.start_at) else if (e.end_at != null) T.full(e.end_at) + " 前" else "时间待定"}",
                        fontSize = 13.sp, modifier = Modifier.weight(1f))
                    Tag(e.status, statusColor(e.status))
                }
            }
        }
    }
}

@Composable
fun CalendarScreen(nav: NavHostController, store: Store) {
    val api = Net.api(store)
    var month by remember { mutableStateOf(YearMonth.now(T.zone)) }
    var picked by remember { mutableStateOf(T.today()) }
    val s = rememberLoad(key = month) { api.events(month.atDay(1).toString(), month.lengthOfMonth()) }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(start = 20.dp, end = 8.dp, top = 20.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("${month.year}年", fontSize = 14.sp, color = Grey)
                Text("${month.monthValue}月", fontSize = 28.sp, fontWeight = FontWeight.Bold)
            }
            IconButton({ month = month.minusMonths(1) }) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowLeft, "上个月") }
            IconButton({ month = month.plusMonths(1) }) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, "下个月") }
        }
        val evs = s.data ?: emptyList()
        val byDay = evs.groupBy { T.date(it.start_at ?: it.confirm_deadline ?: it.end_at) }
        Panel(padding = 8.dp) {
        Row(Modifier.fillMaxWidth()) {
            listOf("一", "二", "三", "四", "五", "六", "日").forEach {
                Text(it, fontSize = 12.sp, color = Grey, modifier = Modifier.weight(1f), textAlign = androidx.compose.ui.text.style.TextAlign.Center)
            }
        }
        val first = month.atDay(1)
        val offset = first.dayOfWeek.value - 1
        val cells = offset + month.lengthOfMonth()
        Column {
            for (w in 0 until (cells + 6) / 7) {
                Row(Modifier.fillMaxWidth()) {
                    for (d in 0 until 7) {
                        val idx = w * 7 + d - offset + 1
                        Box(Modifier.weight(1f).aspectRatio(1.1f).padding(2.dp), contentAlignment = Alignment.Center) {
                            if (idx in 1..month.lengthOfMonth()) {
                                val day = month.atDay(idx)
                                val list = byDay[day].orEmpty()
                                val sel = day == picked
                                Column(Modifier.fillMaxSize().clip(RoundedCornerShape(12.dp)).clickable { picked = day },
                                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
                                    Box(Modifier.size(30.dp).clip(CircleShape)
                                        .background(if (sel) Brand else Color.Transparent)
                                        .then(if (day == T.today() && !sel) Modifier.border(1.5.dp, Brand, CircleShape) else Modifier),
                                        contentAlignment = Alignment.Center) {
                                        Text("$idx", fontSize = 14.sp, fontWeight = if (sel || day == T.today()) FontWeight.Bold else FontWeight.Normal,
                                            color = if (sel) OnBrand else Color.Unspecified)
                                    }
                                    Row(horizontalArrangement = Arrangement.spacedBy(2.dp), modifier = Modifier.height(7.dp).padding(top = 2.dp)) {
                                        list.take(3).forEach { e ->
                                            Box(Modifier.size(5.dp).clip(CircleShape).background(
                                                if (e.status == "已取消") Grey else if (e.status == "待确认") AmberDot else Brand))
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        }
        s.error?.let { ErrorBar(it) { s.refresh() } }
        SectionTitle("${picked.monthValue}月${picked.dayOfMonth}日 ${T.weekday(picked)}", byDay[picked]?.size?.let { "$it 项" })
        val dayList: List<EventBrief> = byDay[picked].orEmpty()
        LazyColumn {
            if (dayList.isEmpty()) item { Empty("这一天没有安排") }
            items(dayList) { e -> EventRow(e, showCountdown = true) { nav.navigate("event/${e.id}") } }
        }
    }
}


/** 今日页的去确认行：倒计时，点一下打开确认链接或查看拟好的回复 */
@Composable
fun GoConfirmRow(e: EventBrief, onOpen: () -> Unit, onLink: (String) -> Unit, onConfirmed: () -> Unit) {
    val (af, ab) = soft(Amber, AmberBg)
    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).clickable(onClick = onOpen),
        shape = RoundedCornerShape(18.dp), colors = CardDefaults.cardColors(containerColor = ab)) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(e.label(), fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f))
                Text(T.left(e.confirm_deadline), color = af, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            }
            Text("${e.name} ${e.start_at?.let { T.full(it) } ?: ""} · 截止 ${T.full(e.confirm_deadline)} · ${e.confirm_method ?: "见原文"}",
                fontSize = 12.sp, color = Grey, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                e.confirm_url?.let { url -> androidx.compose.material3.Button({ onLink(url) }) { Text("打开确认链接") } }
                if (e.confirm_method == "回复邮件")
                    androidx.compose.material3.Button(onOpen) { Text("看拟好的回复") }
                androidx.compose.material3.TextButton(onConfirmed) { Text("我已确认") }
            }
        }
    }
}
