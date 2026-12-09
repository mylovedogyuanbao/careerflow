package com.yingyue.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yingyue.app.EventBrief
import com.yingyue.app.Job
import com.yingyue.app.T
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.temporal.ChronoUnit
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min

/** 曲线上的一个点：几点、标签、颜色、是否已过去 */
data class CurveMark(val hour: Float, val label: String, val color: Color, val weight: Float = 1f, val past: Boolean = false)

private fun hourOf(s: String?): Float? = T.parse(s)?.atZoneSameInstant(T.zone)?.let { it.hour + it.minute / 60f }

/** 今天的事项与确认截止，转成曲线上的点 */
fun dayMarks(today: List<EventBrief>, dueSoon: List<EventBrief>): List<CurveMark> {
    val now = OffsetDateTime.now(T.zone)
    val marks = today.mapNotNull { e ->
        val h = hourOf(e.start_at) ?: return@mapNotNull null
        val past = T.parse(e.start_at)!!.isBefore(now)
        CurveMark(h, "${T.hm(e.start_at)} ${e.name}", if (past) Grey else Brand, 1f, past)
    } + dueSoon.filter { T.date(it.confirm_deadline) == T.today() }.mapNotNull { e ->
        val h = hourOf(e.confirm_deadline) ?: return@mapNotNull null
        CurveMark(h, "${T.hm(e.confirm_deadline)} 确认截止", AmberDot, 0.7f)
    }
    return marks.sortedBy { it.hour }
}

/** 今天的节奏：把事项画成一条忙碌度曲线，虚线是「现在」 */
@Composable
fun DayCurve(marks: List<CurveMark>, modifier: Modifier = Modifier) {
    val tm = rememberTextMeasurer()
    val ink = MaterialTheme.colorScheme.onSurface
    val ring = Paper
    val dark = isDark()
    val fillC = if (dark) Brand.copy(alpha = 0.35f) else CurveFill
    val lineC = if (dark) BrandOnDark else Brand
    val startH = min(8f, (marks.minOfOrNull { it.hour } ?: 9f) - 1f).coerceAtLeast(0f)
    val endH = max(22f, (marks.maxOfOrNull { it.hour } ?: 21f) + 1f).coerceAtMost(24f)
    val nowH = OffsetDateTime.now(T.zone).let { it.hour + it.minute / 60f }
    val desc = if (marks.isEmpty()) "今天没有安排" else "今天的安排：" + marks.joinToString("，") { it.label }
    Canvas(modifier.fillMaxWidth().height(160.dp).semantics { contentDescription = desc }) {
        val top = 34.dp.toPx()
        val bottom = size.height - 20.dp.toPx()
        val x = { h: Float -> (h - startH) / (endH - startH) * size.width }
        fun f(h: Float) = marks.sumOf { m -> (m.weight * exp(-((h - m.hour) * (h - m.hour)) / (2 * 0.55 * 0.55))).toDouble() }.toFloat()
        val peak = max(1f, (0..((endH - startH) * 12).toInt()).maxOf { f(startH + it / 12f) })
        val y = { h: Float -> bottom - (0.06f + 0.94f * f(h) / peak) * (bottom - top) }
        val line = Path()
        val steps = ((endH - startH) * 12).toInt()
        for (i in 0..steps) {
            val h = startH + i / 12f
            if (i == 0) line.moveTo(x(h), y(h)) else line.lineTo(x(h), y(h))
        }
        val fill = Path().apply { addPath(line); lineTo(size.width, bottom); lineTo(0f, bottom); close() }
        drawPath(fill, fillC)
        drawPath(line, lineC, style = Stroke(width = 2.5.dp.toPx()))
        if (nowH in startH..endH) {
            drawLine(ink, Offset(x(nowH), 8.dp.toPx()), Offset(x(nowH), bottom), strokeWidth = 1.5.dp.toPx(),
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f)))
        }
        val style = TextStyle(fontSize = 11.sp, color = ink, fontWeight = FontWeight.Bold)
        var lastRight = -1f
        marks.forEach { m ->
            val c = Offset(x(m.hour), y(m.hour))
            drawCircle(ring, 6.dp.toPx(), c)
            drawCircle(m.color, 4.5.dp.toPx(), c)
            val t = tm.measure(m.label, style.copy(color = if (m.past) Color(0xFF6B8194) else if (m.color == AmberDot) AmberDot else ink))
            val left = (c.x - t.size.width / 2).coerceIn(0f, size.width - t.size.width)
            val ty = if (left < lastRight) c.y + 8.dp.toPx() else c.y - t.size.height - 8.dp.toPx()  // 标签挤在一起时放到下方
            drawText(t, topLeft = Offset(left, ty.coerceAtLeast(0f)))
            lastRight = left + t.size.width + 4.dp.toPx()
        }
        val axis = TextStyle(fontSize = 10.sp, color = Color(0xFF6B8194))
        listOf(startH, (startH + endH) / 2, endH).forEach { h ->
            val t = tm.measure("${h.toInt()}:00", axis)
            drawText(t, topLeft = Offset((x(h) - t.size.width / 2).coerceIn(0f, size.width - t.size.width), size.height - t.size.height))
        }
        if (marks.isEmpty()) {
            val t = tm.measure("今天没有安排，可以好好准备", TextStyle(fontSize = 13.sp, color = Color(0xFF6B8194)))
            drawText(t, topLeft = Offset((size.width - t.size.width) / 2, top))
        }
    }
}

/** 本周每天的事项数：今天主色，有冲突的那天标红 */
@Composable
fun WeekBars(days: List<Pair<LocalDate, Int>>, conflictDays: Set<LocalDate>) {
    val peak = max(1, days.maxOfOrNull { it.second } ?: 1)
    val dark = isDark()
    val rest = if (dark) Color(0xFF2E5A7E) else BarLight
    val now = if (dark) BrandOnDark else Brand
    Row(Modifier.fillMaxWidth().height(96.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.Bottom) {
        days.forEach { (d, n) ->
            val today = d == T.today()
            val clash = d in conflictDays
            Column(Modifier.weight(1f).fillMaxHeight(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Bottom) {
                if (n > 0) Text("$n", fontSize = 10.sp, color = Grey)
                Box(Modifier.fillMaxWidth().height((4 + 40f * n / peak).dp).clip(RoundedCornerShape(6.dp))
                    .background(if (clash) RedDot else if (today) now else rest))
                Spacer(Modifier.height(4.dp))
                Text(if (today) "今" else T.weekday(d).takeLast(1), fontSize = 11.sp,
                    color = if (today || clash) MaterialTheme.colorScheme.onSurface else Grey, fontWeight = if (today || clash) FontWeight.Bold else FontWeight.Normal)
            }
        }
    }
}

/** 各阶段岗位数（实际经历过该阶段才计入，不按顺序替前面的环节补数） */
@Composable
fun StageFunnel(jobs: List<Job>) {
    val rows = STAGES.map { s -> s to jobs.count { it.reached(s) } }.filter { it.first != "体检" || it.second > 0 }
    val peak = max(1, rows.maxOf { it.second })
    val shades = listOf(BarLight, Color(0xFF8DB8D9), Color(0xFF5A99C9), Brand, Color(0xFF0A4F7D), Ok)
    rows.forEachIndexed { i, (s, n) ->
        Row(Modifier.fillMaxWidth().height(26.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(s, fontSize = 12.sp, color = Grey, modifier = Modifier.width(44.dp))
            Box(Modifier.weight(1f)) {
                Box(Modifier.fillMaxWidth(maxOf(0.02f, n.toFloat() / peak)).height(14.dp).clip(RoundedCornerShape(4.dp))
                    .background(if (s == "Offer") Ok else shades[i.coerceAtMost(shades.size - 1)]))
            }
            Text("$n", fontSize = 12.sp, fontWeight = FontWeight.Bold, modifier = Modifier.width(28.dp).padding(start = 8.dp))
        }
    }
}

/** 时间线：每个岗位从第一封通知到最后一个事项，竖线是今天 */
@Composable
fun JobTimeline(jobs: List<Job>, open: (Int) -> Unit) {
    val today = T.today()
    val spans = jobs.mapNotNull { j ->
        val a = T.date(j.first_at) ?: return@mapNotNull null
        val b = T.date(j.last_at)?.let { if (it < today) today else it } ?: today
        Triple(j, a, b)
    }
    if (spans.isEmpty()) { Text("还没有可画的时间线", fontSize = 13.sp, color = Grey); return }
    val start = spans.minOf { it.second }.minusDays(1)
    val end = maxOf(spans.maxOf { it.third }, today).plusDays(2)
    val total = ChronoUnit.DAYS.between(start, end).toFloat().coerceAtLeast(1f)
    val pos = { d: LocalDate -> ChronoUnit.DAYS.between(start, d) / total }
    Row(Modifier.fillMaxWidth()) {
        Text("时间线", fontSize = 13.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
        Text("${start.monthValue}/${start.dayOfMonth} – ${end.monthValue}/${end.dayOfMonth}", fontSize = 12.sp, color = Grey)
    }
    Box(Modifier.fillMaxWidth()) {
        Column {
            spans.forEach { (j, a, b) ->
                val stage = if (j.result != null) j.result else (j.next?.status?.takeIf { it == "待确认" }?.let { "${j.stage ?: ""} · 待确认" } ?: j.stage ?: "")
                val color = when {
                    j.result == "Offer" -> Ok
                    j.result != null -> Grey
                    j.next?.status == "待确认" -> AmberDot
                    else -> Brand
                }
                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable { open(j.id) }.padding(vertical = 7.dp)) {
                    Row {
                        Text(j.company, fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f))
                        Text(stage, fontSize = 12.sp, color = if (color == AmberDot) Amber else if (color == Ok) Ok else MaterialTheme.colorScheme.onSurface, fontWeight = FontWeight.Bold)
                    }
                    Box(Modifier.fillMaxWidth().padding(top = 5.dp).height(10.dp).clip(RoundedCornerShape(5.dp)).background(MaterialTheme.colorScheme.surfaceVariant)) {
                        Row(Modifier.fillMaxWidth()) {
                            val l = pos(a)
                            val w = (pos(b) - l).coerceAtLeast(0.03f)
                            if (l > 0f) Spacer(Modifier.weight(l))
                            Box(Modifier.weight(w).height(10.dp).clip(RoundedCornerShape(5.dp)).background(color))
                            val r = 1f - l - w
                            if (r > 0f) Spacer(Modifier.weight(r))
                        }
                    }
                    j.next?.let { e ->
                        val t = e.start_at?.let { T.full(it) } ?: e.confirm_deadline?.let { "确认截止 " + T.full(it) } ?: e.end_at?.let { T.full(it) + " 前" }
                        if (t != null) Text("${e.name} · $t", fontSize = 11.sp, color = Grey, modifier = Modifier.padding(top = 3.dp))
                    }
                }
            }
        }
        // 今天
        Row(Modifier.matchParentSize()) {
            val p = pos(today).coerceIn(0f, 1f)
            if (p > 0f) Spacer(Modifier.weight(p))
            Box(Modifier.width(1.5.dp).fillMaxHeight().background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.7f)))
            if (p < 1f) Spacer(Modifier.weight(1f - p))
        }
    }
    Row(Modifier.fillMaxWidth().padding(top = 4.dp)) {
        Text("${start.monthValue}/${start.dayOfMonth}", fontSize = 10.sp, color = Grey, modifier = Modifier.weight(1f))
        Text("今天 ${today.monthValue}/${today.dayOfMonth}", fontSize = 10.sp, color = MaterialTheme.colorScheme.onSurface, fontWeight = FontWeight.Bold)
        Text("${end.monthValue}/${end.dayOfMonth}", fontSize = 10.sp, color = Grey, modifier = Modifier.weight(1f),
            textAlign = androidx.compose.ui.text.style.TextAlign.End)
    }
}

/** 近 N 天每天整理出的招聘通知数，最后一根是今天 */
@Composable
fun DailyBars(counts: List<Int>) {
    val peak = max(1, counts.maxOrNull() ?: 1)
    Row(Modifier.fillMaxWidth().height(60.dp), horizontalArrangement = Arrangement.spacedBy(5.dp), verticalAlignment = Alignment.Bottom) {
        counts.forEachIndexed { i, n ->
            Box(Modifier.weight(1f).height((3 + 52f * n / peak).dp).clip(RoundedCornerShape(3.dp))
                .background(if (i == counts.size - 1) Brand else BarLight))
        }
    }
}

