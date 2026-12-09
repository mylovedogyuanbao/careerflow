package com.yingyue.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yingyue.app.EventBrief
import com.yingyue.app.Job
import com.yingyue.app.T
import java.time.Duration
import java.time.LocalDate
import java.time.OffsetDateTime
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin

// H 方案「表盘夜空风」专用图表
private val Track = Color(0xFF2A2C52)
private val Sunset = Color(0xFFFF9F6B)
private val Rose = Color(0xFFFF7A8A)
private val Lilac = Color(0xFFB8B6F0)
private val Mint = Color(0xFF7EE0B5)
private val Mist = Color(0xFF7E7DA3)

private fun hourOf(s: String?): Float? = T.parse(s)?.atZoneSameInstant(T.zone)?.let { it.hour + it.minute / 60f }

/** 距离某个时间还有多久，例如「2 小时 15 分后」「3 天后」 */
fun untilText(s: String?): String? {
    val t = T.parse(s) ?: return null
    val d = Duration.between(OffsetDateTime.now(T.zone), t)
    if (d.isNegative) return null
    val h = d.toHours()
    return when {
        h >= 48 -> "${h / 24} 天后"
        h >= 1 -> "$h 小时 ${d.toMinutes() % 60} 分后"
        else -> "${d.toMinutes()} 分钟后"
    }
}

/** 今日 24 小时表盘：每件事是一段弧，金点是「现在」，中间是下一项 */
@Composable
fun DayDial(today: List<EventBrief>, next: EventBrief?, onNext: () -> Unit) {
    val tm = rememberTextMeasurer()
    val now = OffsetDateTime.now(T.zone)
    val nowH = now.hour + now.minute / 60f
    val arcs = today.filter { it.status != "已取消" }.mapNotNull { e ->
        val a = hourOf(e.start_at) ?: return@mapNotNull null
        val b = hourOf(e.end_at)?.takeIf { it > a } ?: (a + 1f)
        val past = T.parse(e.end_at ?: e.start_at)?.isBefore(now) == true
        Triple(a, b.coerceAtMost(24f), if (past) Mist else if (e.status == "待确认") Sunset else Brand)
    }
    val desc = if (arcs.isEmpty()) "今天没有安排" else "今天 ${arcs.size} 件事：" + today.joinToString("，") { "${T.hm(it.start_at)} ${it.name}" }
    Box(Modifier.fillMaxWidth().height(250.dp).semantics { contentDescription = desc }, contentAlignment = Alignment.Center) {
        Canvas(Modifier.size(240.dp)) {
            val stroke = 16.dp.toPx()
            val r = size.minDimension / 2 - stroke
            val c = center
            val tl = Offset(c.x - r, c.y - r)
            val sz = Size(r * 2, r * 2)
            drawArc(Track, 0f, 360f, false, tl, sz, style = Stroke(stroke))
            arcs.forEach { (a, b, col) ->
                drawArc(col, a / 24f * 360f - 90f, max(4f, (b - a) / 24f * 360f), false, tl, sz, style = Stroke(stroke, cap = StrokeCap.Round))
            }
            // 刻度：每小时一个点，0/6/12/18 标数字
            for (h in 0 until 24) {
                val ang = Math.toRadians((h / 24.0) * 360 - 90)
                val rr = r - stroke - 4.dp.toPx()
                drawCircle(if (h % 6 == 0) Lilac else Track, if (h % 6 == 0) 2.dp.toPx() else 1.3.dp.toPx(),
                    Offset(c.x + (rr * cos(ang)).toFloat(), c.y + (rr * sin(ang)).toFloat()))
            }
            listOf(0, 6, 12, 18).forEach { h ->
                val ang = Math.toRadians((h / 24.0) * 360 - 90)
                val rr = r + stroke / 2 + 8.dp.toPx()
                val t = tm.measure("$h", TextStyle(fontSize = 10.sp, color = Mist))
                drawText(t, topLeft = Offset(c.x + (rr * cos(ang)).toFloat() - t.size.width / 2, c.y + (rr * sin(ang)).toFloat() - t.size.height / 2))
            }
            moonDot(c, r, nowH)
        }
        Column(Modifier.width(150.dp).clickable(enabled = next != null, onClick = onNext), horizontalAlignment = Alignment.CenterHorizontally) {
            if (next == null) {
                Text("今天没有安排", fontSize = 15.sp, fontWeight = FontWeight.Bold)
                Text("可以好好准备", fontSize = 12.sp, color = Grey)
            } else {
                Text("下一项", fontSize = 12.sp, color = Grey)
                val sameDay = T.date(next.start_at) == T.today()
                Text(if (sameDay) T.hm(next.start_at) else T.full(next.start_at).substringBefore(" "),
                    fontSize = if (sameDay) 34.sp else 24.sp, fontWeight = FontWeight.Bold, color = Brand)
                Text("${next.company} · ${next.name}", fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
                untilText(next.start_at)?.let { Text(it, fontSize = 12.sp, color = Grey) }
            }
        }
    }
}

private fun DrawScope.moonDot(c: Offset, r: Float, h: Float) {
    val ang = Math.toRadians((h / 24.0) * 360 - 90)
    val p = Offset(c.x + (r * cos(ang)).toFloat(), c.y + (r * sin(ang)).toFloat())
    drawCircle(Brand.copy(alpha = 0.25f), 13.dp.toPx(), p)
    drawCircle(Brand, 7.dp.toPx(), p)
    drawCircle(Color(0xFF12132B), 3.dp.toPx(), p)
}

/** 一个圆环：fraction 为填满比例 */
@Composable
fun Ring(fraction: Float, color: Color, size: Dp, width: Dp, content: @Composable () -> Unit = {}) {
    Box(Modifier.size(size), contentAlignment = Alignment.Center) {
        Canvas(Modifier.size(size)) {
            val w = width.toPx()
            val tl = Offset(w / 2, w / 2)
            val sz = Size(this.size.width - w, this.size.height - w)
            drawArc(Track, 0f, 360f, false, tl, sz, style = Stroke(w))
            if (fraction > 0f) drawArc(color, -90f, 360f * fraction.coerceIn(0f, 1f), false, tl, sz, style = Stroke(w, cap = StrokeCap.Round))
        }
        content()
    }
}

/** 本周每天一个小圆环：越满越忙，有冲突的那天是橙色，今天外面加一圈 */
@Composable
fun WeekRings(days: List<Pair<LocalDate, Int>>, conflictDays: Set<LocalDate>) {
    val peak = max(1, days.maxOfOrNull { it.second } ?: 1)
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        days.forEach { (d, n) ->
            val today = d == T.today()
            val clash = d in conflictDays
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Box(Modifier.size(40.dp).then(if (today) Modifier.clip(RoundedCornerShape(20.dp)) else Modifier), contentAlignment = Alignment.Center) {
                    if (today) Ring(1f, Brand.copy(alpha = 0.5f), 40.dp, 1.5.dp)
                    Ring(n.toFloat() / peak, if (clash) Sunset else Brand, 32.dp, 5.dp) {
                        if (n > 0) Text("$n", fontSize = 10.sp, color = MaterialTheme.colorScheme.onSurface)
                    }
                }
                Spacer(Modifier.height(4.dp))
                Text(if (today) "今" else T.weekday(d).takeLast(1), fontSize = 11.sp,
                    color = if (today || clash || n > 0) MaterialTheme.colorScheme.onSurface else Mist,
                    fontWeight = if (today) FontWeight.Bold else FontWeight.Normal)
            }
        }
    }
}

/** 进度线：每个岗位一个圆环，填满就是 Offer */
@Composable
fun JobRings(jobs: List<Job>, open: (Int) -> Unit) {
    jobs.chunked(2).forEach { pair ->
        Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            pair.forEach { j ->
                val step = j.walked
                val passed = j.steps.count { it.done && !it.cancelled }
                val pending = j.next?.status == "待确认"
                val col = when {
                    j.result == "Offer" -> Mint
                    j.result != null -> Mist
                    pending -> Sunset
                    step <= 2 -> Lilac
                    else -> Brand
                }
                Column(Modifier.weight(1f).clip(RoundedCornerShape(18.dp)).clickable { open(j.id) }.padding(8.dp),
                    horizontalAlignment = Alignment.CenterHorizontally) {
                    // 圆环：已知步骤里过去了多少（各家总步数不同，不按固定 5 步算）；拿到结果就画满
                    Ring(if (j.result != null) 1f else if (step > 0) passed.toFloat() / step else 0f, col, 76.dp, 8.dp) {
                        Text("$step 步", fontSize = 13.sp, fontWeight = FontWeight.Bold, color = col)
                    }
                    Spacer(Modifier.height(6.dp))
                    Text(j.company, fontSize = 14.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(j.position ?: "", fontSize = 11.sp, color = Grey, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(j.result ?: ((j.next?.name ?: j.stage ?: "") + if (pending) " · 待确认" else ""), fontSize = 11.sp, color = col)
                }
            }
            if (pair.size == 1) Spacer(Modifier.weight(1f))
        }
    }
}

/** 接下来的事：按时间排的一列 */
@Composable
fun NextList(jobs: List<Job>, open: (Int) -> Unit) {
    val items = jobs.mapNotNull { j -> j.next?.let { j to it } }
        .sortedBy { (_, e) -> T.parse(e.start_at ?: e.confirm_deadline ?: e.end_at) }.take(5)
    if (items.isEmpty()) { Text("暂时没有接下来的事项", fontSize = 13.sp, color = Grey); return }
    items.forEachIndexed { i, (j, e) ->
        val at = e.start_at ?: e.confirm_deadline ?: e.end_at
        val d = T.date(at)
        val whenTxt = if (d == T.today()) "今天" else d?.let { "${it.monthValue}/${it.dayOfMonth}" } ?: ""
        Row(Modifier.fillMaxWidth().clickable { open(j.id) }.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(whenTxt, fontSize = 12.sp, color = if (e.status == "待确认") Sunset else Brand, fontWeight = FontWeight.Bold, modifier = Modifier.width(48.dp))
            Text("${T.hm(at)} ${j.company}${e.name}" + if (e.status == "待确认") "（待确认）" else "", fontSize = 13.sp,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (i < items.size - 1) Box(Modifier.fillMaxWidth().height(1.dp).clip(RoundedCornerShape(1.dp)).then(Modifier.padding(0.dp))) {
            Canvas(Modifier.fillMaxWidth().height(1.dp)) { drawRect(Track) }
        }
    }
}
