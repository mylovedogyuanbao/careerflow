package com.yingyue.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yingyue.app.Job
import com.yingyue.app.JobStep
import com.yingyue.app.T

/**
 * 招聘流程按公司实际收到的通知一步一步往后长：各家步骤数不同（有的 3 步，有的 8 步），
 * 招聘方也不会提前告知一共几轮，所以只画走过的步骤和下一步，不显示"第几步 / 共几步"。
 */

private val LineColor = Color(0xFFD5DEE6)

/** 下一步：第一个没取消、还没过去的步骤 */
private fun Job.nextIndex(): Int = steps.indexOfFirst { !it.cancelled && !it.done }

private fun JobStep.whenText(): String = when (time_kind) {
    "start" -> T.full(time)
    "due" -> T.full(time) + " 前"
    "received" -> "收到于 " + T.full(time).substringBefore(" ")
    else -> "时间待定"
}

/** 结果文字：Offer / 未通过等；没有结果为 null */
private fun Job.resultText(): String? = when (result) {
    null -> null
    "Offer" -> "收到 Offer"
    "已出结果" -> "已出结果（未通过）"
    else -> result
}

/** 岗位详情页：竖向时间线。走过的打勾，下一步高亮，取消的划掉，最后接"后续待通知"或结果。 */
@Composable
fun StepTimeline(j: Job, open: (Int) -> Unit) {
    val next = j.nextIndex()
    val tail = j.resultText()
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
        if (j.steps.isEmpty()) {
            Text("还没有具体安排", fontSize = 13.sp, color = Grey, modifier = Modifier.padding(vertical = 8.dp))
        }
        j.steps.forEachIndexed { i, st ->
            val isNext = i == next
            Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min)
                .then(if (st.event_id != null) Modifier.clickable { open(st.event_id) } else Modifier)) {
                // 左侧：节点 + 竖线
                Column(Modifier.width(28.dp).fillMaxHeight(), horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.width(2.dp).height(10.dp).background(if (i == 0) Color.Transparent else LineColor))
                    StepDot(st, isNext)
                    Box(Modifier.width(2.dp).weight(1f).background(LineColor))
                }
                Column(Modifier.weight(1f).padding(start = 8.dp, top = 4.dp, bottom = 14.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(st.label, fontSize = 16.sp, fontWeight = if (isNext) FontWeight.Bold else FontWeight.SemiBold,
                            color = if (st.cancelled) Grey else if (isNext) Brand else Color.Unspecified,
                            textDecoration = if (st.cancelled) TextDecoration.LineThrough else null)
                        if (st.round != null && st.round != st.stage) Text(st.stage, fontSize = 11.sp, color = Grey)
                        Box(Modifier.weight(1f))
                        if (isNext || st.cancelled || st.status == "已截止") Tag(st.status, statusColor(st.status))
                    }
                    Text(st.whenText(), fontSize = 13.sp, color = if (isNext) Color.Unspecified else Grey,
                        textDecoration = if (st.cancelled) TextDecoration.LineThrough else null)
                    st.previous_start?.let { Text("原定 ${T.full(it)}，已改期", fontSize = 11.sp, color = Amber) }
                }
            }
        }
        // 收尾：有结果写结果；没有就是一条虚线"后续待通知"
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.width(28.dp), contentAlignment = Alignment.Center) {
                if (tail != null) Box(Modifier.size(12.dp).clip(CircleShape).background(if (j.result == "Offer") Ok else Grey))
                else Canvas(Modifier.width(2.dp).height(22.dp)) {
                    drawLine(LineColor, Offset(size.width / 2, 0f), Offset(size.width / 2, size.height), strokeWidth = size.width,
                        pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f)))
                }
            }
            Text(tail ?: "后续待通知", fontSize = 13.sp, color = if (j.result == "Offer") Ok else Grey,
                fontWeight = if (tail != null) FontWeight.Bold else FontWeight.Normal, modifier = Modifier.padding(start = 8.dp))
        }
    }
}

@Composable
private fun StepDot(st: JobStep, isNext: Boolean) {
    when {
        st.cancelled -> Box(Modifier.size(12.dp).clip(CircleShape).border(2.dp, Grey, CircleShape))
        isNext -> Box(Modifier.size(16.dp).clip(CircleShape).background(Brand.copy(alpha = 0.18f)), contentAlignment = Alignment.Center) {
            Box(Modifier.size(9.dp).clip(CircleShape).background(Brand))
        }
        st.done -> Box(Modifier.size(16.dp).clip(CircleShape).background(Brand), contentAlignment = Alignment.Center) {
            Text("✓", fontSize = 10.sp, color = OnBrand, fontWeight = FontWeight.Bold)
        }
        else -> Box(Modifier.size(12.dp).clip(CircleShape).border(2.dp, Brand, CircleShape))  // 已排上但不是最近的一步
    }
}

/** 岗位列表里的一行小节点：最近几步 + 下一步，前面太多就省略；右边写"已走 N 步"，不写总数。 */
@Composable
fun StepChips(j: Job, keep: Int = 3) {
    val next = j.nextIndex()
    val upto = if (next >= 0) next else j.steps.lastIndex
    val shown = j.steps.withIndex().filter { !it.value.cancelled && it.index <= upto }.takeLast(keep)
    val hidden = j.steps.take(upto + 1).count { !it.cancelled } - shown.size
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically) {
            if (hidden > 0) Text("… ", fontSize = 12.sp, color = Grey)
            shown.forEachIndexed { k, (i, st) ->
                if (k > 0) Text(" › ", fontSize = 12.sp, color = Grey)
                val isNext = i == next
                Text(st.label + if (st.done) " ✓" else if (isNext && st.time != null) " " + T.full(st.time).substringBefore(" ") else "",
                    fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    color = if (isNext) Brand else Grey, fontWeight = if (isNext) FontWeight.Bold else FontWeight.Normal)
            }
            if (j.steps.isEmpty()) Text("等待第一条安排", fontSize = 12.sp, color = Grey)
            else if (next < 0 && j.result == null) Text(" › 等结果", fontSize = 12.sp, color = Grey)
        }
        if (j.walked > 0) Text("已走 ${j.walked} 步", fontSize = 11.sp, color = Grey, modifier = Modifier.padding(start = 6.dp))
    }
}
