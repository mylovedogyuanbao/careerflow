package com.yingyue.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yingyue.app.EventBrief
import com.yingyue.app.Job
import com.yingyue.app.T
import java.time.OffsetDateTime

// F 方案「温暖安心风」专用组件：语气放松，用暖色块代替图表

private val Orange = Color(0xFFE07A3F)
private val Honey = Color(0xFFD98A0B)
private val Brick = Color(0xFFC8553D)
private val Violet = Color(0xFF7B68A6)
private val Leaf = Color(0xFF5C9E6C)
private val Butter = Color(0xFFFFE9C7)
private val Blush = Color(0xFFFFDCD3)

/** 按时段问好 */
fun greeting(): String = when (OffsetDateTime.now(T.zone).hour) {
    in 5..10 -> "早上好"
    in 11..13 -> "中午好"
    in 14..18 -> "下午好"
    else -> "晚上好"
}

/** 今日页大标题：事情越少语气越轻 */
@Composable
fun WarmHeader(over: String, count: Int) {
    Column(Modifier.padding(start = 20.dp, end = 20.dp, top = 20.dp, bottom = 8.dp)) {
        Text(over, fontSize = 14.sp, color = Grey)
        Text(if (count == 0) "今天没有安排" else "今天只有 $count 件事", fontSize = 28.sp, fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(top = 4.dp))
        Text(if (count == 0) "歇一歇，也可以提前准备" else "慢慢来", fontSize = 28.sp, fontWeight = FontWeight.Bold, color = Orange)
    }
}

/** 下一件事：桃色卡片，右上角几个装饰圆 */
@Composable
fun WarmNextCard(e: EventBrief, onClick: () -> Unit) {
    Box(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clip(RoundedCornerShape(28.dp)).background(Peach)
        .clickable(onClick = onClick)) {
        Box(Modifier.align(Alignment.TopEnd).size(150.dp).offset(x = 50.dp, y = (-50).dp).clip(CircleShape).background(Color(0xFFFFD8BF)))
        Box(Modifier.align(Alignment.BottomEnd).size(64.dp).offset(x = (-24).dp, y = (-22).dp).clip(CircleShape).background(Apricot))
        Box(Modifier.align(Alignment.BottomEnd).size(28.dp).offset(x = (-100).dp, y = (-30).dp).clip(CircleShape).background(Color(0xFFD8CDEB)))
        Column(Modifier.padding(20.dp)) {
            Text("下一件" + (untilText(e.start_at)?.let { " · $it" } ?: ""), fontSize = 13.sp, color = Color(0xFF8F3F14))
            val sameDay = T.date(e.start_at) == T.today()
            Text((if (sameDay) T.hm(e.start_at) else T.full(e.start_at)) + " " + e.name, fontSize = 24.sp, fontWeight = FontWeight.Bold,
                modifier = Modifier.padding(top = 6.dp, end = 60.dp))
            Text(listOfNotNull(e.company, e.position, e.location).joinToString(" · "), fontSize = 13.sp, color = Color(0xFF6E6268),
                maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
            Row(Modifier.padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("看看详情", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Cream,
                    modifier = Modifier.clip(RoundedCornerShape(22.dp)).background(Ink).padding(horizontal = 18.dp, vertical = 10.dp))
            }
        }
    }
}

/** 「需要你看一眼」的三块：去确认 / 时间撞了 / 帮我认认 */
@Composable
fun LookTiles(confirm: Int, confirmSub: String, clash: Int, clashSub: String, review: Int, onConfirm: () -> Unit, onReview: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Tile(Modifier.weight(1f), confirm, "去确认", confirmSub, Butter, Honey, onConfirm)
        Tile(Modifier.weight(1f), clash, "时间撞了", clashSub, Blush, Brick, onConfirm)
        Tile(Modifier.weight(1f), review, "帮我认认", if (review > 0) "$review 封通知待核实" else "都认清了", Lavender, Violet, onReview)
    }
}

@Composable
private fun Tile(modifier: Modifier, n: Int, title: String, sub: String, bg: Color, dot: Color, onClick: () -> Unit) {
    Column(modifier.heightIn(min = 104.dp).clip(RoundedCornerShape(22.dp)).background(if (n > 0) bg else Sand)
        .clickable(enabled = n > 0, onClick = onClick).padding(horizontal = 12.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(Modifier.size(30.dp).clip(CircleShape).background(if (n > 0) dot else Color(0xFFCFC4C8)), contentAlignment = Alignment.Center) {
            Text("$n", color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.Bold)
        }
        Text(title, fontSize = 15.sp, fontWeight = FontWeight.Bold)
        Text(sub, fontSize = 11.sp, color = Color(0xFF6E6268), maxLines = 2, overflow = TextOverflow.Ellipsis, lineHeight = 15.sp)
    }
}

/** 今天的安排：时间 + 小圆点，已过去的变灰打勾 */
@Composable
fun TodayAgenda(today: List<EventBrief>, dueToday: List<EventBrief>, open: (Int) -> Unit) {
    val now = OffsetDateTime.now(T.zone)
    val rows = (today.filter { it.status != "已取消" }.map { e -> Triple(e.start_at, "${e.name} · ${e.company}", e) } +
        dueToday.map { e -> Triple(e.confirm_deadline, "确认截止 · ${e.company}", e) }).sortedBy { T.parse(it.first) }
    Panel(padding = 6.dp) {
        if (rows.isEmpty()) Text("今天没有安排，可以好好休息一下", fontSize = 14.sp, color = Grey, modifier = Modifier.padding(14.dp))
        rows.forEachIndexed { i, (at, title, e) ->
            val past = T.parse(at)?.isBefore(now) == true
            val dot = when { past -> Color(0xFFCFC4C8); title.startsWith("确认截止") -> Honey; else -> Apricot }
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).clickable { open(e.id) }.padding(horizontal = 12.dp, vertical = 13.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Text(T.hm(at), fontSize = 14.sp, fontWeight = FontWeight.Bold, color = if (past) Grey else Ink, modifier = Modifier.width(56.dp))
                Box(Modifier.size(10.dp).clip(CircleShape).background(dot))
                Spacer(Modifier.width(10.dp))
                Text(title + if (past) " ✓" else "", fontSize = 14.sp, color = if (past) Grey else Ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (i < rows.size - 1) Box(Modifier.fillMaxWidth().padding(horizontal = 12.dp).height(1.dp).background(Sand))
        }
    }
}

/** 进度线标题下的一句话 */
fun jobsSummary(jobs: List<Job>): String {
    val active = jobs.count { it.result == null }
    val offers = jobs.count { it.result == "Offer" }
    return "$active 个岗位在路上" + if (offers > 0) "，$offers 个已经拿到 Offer" else ""
}

/** 给岗位的一句贴心话 */
fun friendlyNext(j: Job): String {
    val e = j.next
    return when {
        j.result == "Offer" -> "恭喜！拿到 Offer 了"
        j.result != null -> "这一个先告一段落（${j.result}）"
        e == null -> "暂时没有新安排，耐心等消息"
        e.status == "待确认" && e.confirm_deadline != null ->
            "记得 ${T.full(e.confirm_deadline)} 前确认" + (e.start_at?.let { " ${T.full(it).substringBefore(" ")}的${e.name}" } ?: e.name)
        T.date(e.start_at) == T.today() -> "今天 ${T.hm(e.start_at)} ${e.name}，加油"
        e.start_at != null -> "${T.full(e.start_at)} ${e.name}，提前准备一下"
        e.end_at != null -> "${e.name}请在 ${T.full(e.end_at)} 前完成"
        else -> "下一步：${e.name}"
    }
}

/** 岗位卡片：按状态换底色，下面一行是这家公司实际走过的几步 */
@Composable
fun WarmJobCard(j: Job, onClick: () -> Unit) {
    val step = j.walked
    val pending = j.next?.status == "待确认"
    val (bg, fg) = when {
        j.result == "Offer" -> Sage to Leaf
        j.result != null -> Sand to Color(0xFF9A8E92)
        pending -> Color(0xFFFFEBC9) to Honey
        step <= 2 -> Lavender to Violet
        else -> Peach to Orange
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clip(RoundedCornerShape(26.dp)).background(bg)
        .clickable(onClick = onClick).padding(horizontal = 18.dp, vertical = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(j.company, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                Text(listOfNotNull(j.position, j.job_type.takeIf { it != "未分类" }).joinToString(" · "), fontSize = 12.sp,
                    color = Color(0xFF6E6268), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Text(j.result ?: ((j.next?.name ?: j.stage ?: "") + if (pending) " · 待确认" else ""), fontSize = 12.sp, fontWeight = FontWeight.Bold,
                modifier = Modifier.clip(RoundedCornerShape(12.dp)).background(Color.White.copy(alpha = 0.7f)).padding(horizontal = 10.dp, vertical = 4.dp))
        }
        StepChips(j)
        Text(friendlyNext(j), fontSize = 13.sp, color = Ink)
    }
}
