package com.yingyue.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigation.NavHostController
import com.yingyue.app.JobCand
import com.yingyue.app.Net
import com.yingyue.app.ReviewDecision
import com.yingyue.app.ReviewItem
import com.yingyue.app.Store
import com.yingyue.app.T
import com.yingyue.app.TimeItem
import com.yingyue.app.friendly
import kotlinx.coroutines.launch

/** 岗位选择：已有岗位、新建岗位、手填公司 */
private sealed interface JobPick {
    data class Existing(val id: Int) : JobPick
    data object New : JobPick
    data class Typed(val company: String, val position: String?) : JobPick
}

/** 时间选择：备选之一或自己填写；value 为空串表示清除 */
private data class TimePick(val value: String, val custom: Boolean = false)

private fun initialJob(r: ReviewItem): JobPick? = when {
    !r.need_job -> null
    r.suggested_job_id != null -> JobPick.Existing(r.suggested_job_id)
    r.candidates.isEmpty() && r.new_job != null -> JobPick.New
    else -> null
}

private fun initialTimes(r: ReviewItem): Map<String, TimePick> =
    // 只预选推算结果；推算不出（如只写了几点）时不替学生猜，必须自己点选
    r.times.filter { it.guess != null }.mapNotNull { t -> t.alternatives.firstOrNull()?.let { t.field to TimePick(it.value ?: "") } }.toMap()

/** 待核实（02 §2.2.2）：拿不准的原因、可能的岗位及依据、时间推算依据与备选，学生一键决定。 */
@Composable
fun ReviewScreen(nav: NavHostController, store: Store) {
    val api = Net.api(store)
    val scope = rememberCoroutineScope()
    val s = rememberLoad { api.review() }
    var msg by remember { mutableStateOf<String?>(null) }
    fun decide(id: Int, d: ReviewDecision, done: String) = scope.launch {
        try {
            api.decide(id, d)
            msg = done
            s.refresh()
        } catch (e: Exception) { s.error = e.friendly() }
    }
    Scaffold(topBar = { BackBar(nav, "待核实") }) { pad ->
        Column(Modifier.padding(pad)) {
            msg?.let { Banner("已处理", it, Brand, Color(0xFFE3EFF8)) { msg = null } }
            LoadBox(s) { list ->
                LazyColumn {
                    if (list.isEmpty()) item { Empty("没有需要核实的通知") }
                    else item {
                        Text("系统拿不准的通知放在这里。有把握的选项已按依据预先选好，没把握的需要你点选；核对无误点「确认」即可。",
                            fontSize = 12.sp, color = Grey, modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
                    }
                    items(list, key = { it.id }) { r ->
                        ReviewCard(r, onOpen = { nav.navigate("notice/${r.id}") },
                            onIgnore = { decide(r.id, ReviewDecision(ignore = true), "已忽略这条通知") },
                            onDecide = { d, done -> decide(r.id, d, done) })
                    }
                }
            }
        }
    }
}

@Composable
private fun ReviewCard(r: ReviewItem, onOpen: () -> Unit, onIgnore: () -> Unit, onDecide: (ReviewDecision, String) -> Unit) {
    var job by remember(r.id) { mutableStateOf(initialJob(r)) }
    val times = remember(r.id) { mutableStateMapOf<String, TimePick>().apply { putAll(initialTimes(r)) } }
    var changeJob by remember(r.id) { mutableStateOf(false) }
    var showOthers by remember(r.id) { mutableStateOf(false) }
    var typing by remember(r.id) { mutableStateOf(false) }
    var editTime by remember(r.id) { mutableStateOf<TimeItem?>(null) }
    val all = r.candidates + r.others
    val jobOk = !r.need_job || job != null
    val missing = r.times.filter { t -> t.required && times[t.field]?.value.isNullOrEmpty() }
    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), shape = RoundedCornerShape(22.dp),
        colors = CardDefaults.cardColors(containerColor = Paper)) {
        Column(Modifier.padding(16.dp)) {
            Text(r.subject ?: "（无主题）", fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 2)
            Text(listOfNotNull(if (r.source == "share") "分享导入" else if (r.folder == "junk") "垃圾邮件" else "邮件",
                r.received_at?.let { T.full(it) }).joinToString(" · ") +
                "  ·  识别为：${r.company ?: "（没写公司）"} ${r.position ?: ""} ${r.stage ?: ""}",
                fontSize = 12.sp, color = Grey)
            Spacer(Modifier.height(6.dp))
            val (af, ab) = soft(Amber, AmberBg)
            if (r.reasons.isNotEmpty()) Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(ab).padding(10.dp)) {
                Text("为什么拿不准", fontSize = 11.sp, color = af, fontWeight = FontWeight.Bold)
                r.reasons.forEach { Text("· ${it.text}", fontSize = 13.sp, color = af) }
            }

            // ---- 岗位 ----
            if (r.need_job || changeJob) {
                SubTitle("属于哪个岗位？")
                r.candidates.forEach { c -> JobOption(c, job == JobPick.Existing(c.id), c.id == r.suggested_job_id) { job = JobPick.Existing(c.id) } }
                r.new_job?.let { n ->
                    Choice(job == JobPick.New, "新建岗位：${n.company} ${n.position ?: ""}",
                        if (r.candidates.isEmpty()) "没有找到相像的已有岗位" else "以上都不是，是一个新投递的岗位") { job = JobPick.New }
                }
                (job as? JobPick.Typed)?.let { t -> Choice(true, "填写的公司：${t.company} ${t.position ?: ""}", null) {} }
                if (r.others.isNotEmpty()) {
                    if (showOthers) r.others.forEach { c -> JobOption(c, job == JobPick.Existing(c.id), false) { job = JobPick.Existing(c.id) } }
                    else TextButton({ showOthers = true }) { Text("从其他 ${r.others.size} 个岗位里选", fontSize = 13.sp) }
                }
                TextButton({ typing = true }) { Text("都不对，自己填写公司", fontSize = 13.sp) }
            } else r.current_job?.let { c ->
                SubTitle("岗位")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${c.company} ${c.position ?: ""}", fontSize = 14.sp, modifier = Modifier.weight(1f))
                    TextButton({ changeJob = true; job = JobPick.Existing(c.id) }) { Text("改归属", fontSize = 13.sp) }
                }
                if (c.why.isNotEmpty()) Text(c.why.joinToString("；"), fontSize = 12.sp, color = Grey)
            }

            // ---- 时间 ----
            r.times.forEach { t ->
                SubTitle(t.label)
                Text(t.basis, fontSize = 12.sp, color = Grey, lineHeight = 17.sp)
                t.alternatives.forEach { a ->
                    val v = a.value ?: ""
                    Choice(times[t.field]?.let { !it.custom && it.value == v } == true, a.label, null) { times[t.field] = TimePick(v) }
                }
                val cur = times[t.field]
                if (cur?.custom == true) Choice(true, "自己填写：${cur.value.take(16).replace("T", " ")}", null) {}
                TextButton({ editTime = t }) { Text(if (t.alternatives.isEmpty()) "填写${t.label}" else "都不对，自己填写", fontSize = 13.sp) }
            }

            HorizontalDivider(Modifier.padding(vertical = 8.dp))
            if (!jobOk) Text("请先选择岗位", fontSize = 12.sp, color = Red)
            missing.forEach { Text("请选择或填写${it.label}", fontSize = 12.sp, color = Red) }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Button({
                    val p = job
                    val d = ReviewDecision(
                        job_id = (p as? JobPick.Existing)?.id?.takeIf { r.need_job || changeJob },
                        new_job = p == JobPick.New,
                        company = (p as? JobPick.Typed)?.company, position = (p as? JobPick.Typed)?.position,
                        times = times.mapValues { it.value.value })
                    val name = when (p) {
                        is JobPick.Existing -> all.firstOrNull { it.id == p.id }?.let { "已归入 ${it.company}" } ?: "已确认"
                        JobPick.New -> "已新建岗位 ${r.new_job?.company ?: ""}"
                        is JobPick.Typed -> "已归入 ${p.company}"
                        null -> "已确认"
                    }
                    onDecide(d, name + (if (times.isNotEmpty()) "，时间已按所选写入，提醒随之重排" else ""))
                }, enabled = jobOk && missing.isEmpty()) { Text("确认") }
                TextButton(onOpen) { Text("看原文") }
                Spacer(Modifier.weight(1f))
                TextButton(onIgnore) { Text("忽略", color = Grey) }
            }
        }
    }
    editTime?.let { t ->
        TimeDialog(times[t.field]?.value?.take(16)?.replace("T", " ") ?: "", { editTime = null }, title = "填写${t.label}",
            note = t.text?.let { "原文：“$it”" } ?: "按原文核对后填写") { iso ->
            editTime = null
            times[t.field] = TimePick(iso, custom = true)
        }
    }
    if (typing) {
        var company by remember { mutableStateOf(r.company ?: "") }
        var position by remember { mutableStateOf(r.position ?: "") }
        AlertDialog(onDismissRequest = { typing = false }, title = { Text("这条通知属于哪家公司？") },
            text = {
                Column {
                    OutlinedTextField(company, { company = it }, label = { Text("公司") }, singleLine = true)
                    OutlinedTextField(position, { position = it }, label = { Text("岗位（可不填）") }, singleLine = true)
                    Text("名称和已有岗位一致时会自动归入，否则新建岗位。", fontSize = 12.sp, color = Grey)
                }
            },
            confirmButton = { TextButton({
                typing = false
                job = JobPick.Typed(company.trim(), position.trim().ifBlank { null })
            }, enabled = company.isNotBlank()) { Text("确定") } },
            dismissButton = { TextButton({ typing = false }) { Text("取消") } })
    }
}

@Composable
private fun SubTitle(text: String) {
    Text(text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, modifier = Modifier.padding(top = 10.dp, bottom = 2.dp))
}

@Composable
private fun Choice(selected: Boolean, title: String, sub: String?, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp).clip(RoundedCornerShape(12.dp))
        .background(if (selected) MaterialTheme.colorScheme.secondaryContainer else Color.Transparent)
        .clickable(onClick = onClick).padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected, onClick)
        Column(Modifier.weight(1f)) {
            Text(title, fontSize = 14.sp)
            sub?.let { Text(it, fontSize = 12.sp, color = Grey) }
        }
    }
}

@Composable
private fun JobOption(c: JobCand, selected: Boolean, suggested: Boolean, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp).clip(RoundedCornerShape(12.dp))
        .background(if (selected) MaterialTheme.colorScheme.secondaryContainer else Color.Transparent)
        .clickable(onClick = onClick).padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected, onClick)
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${c.company} ${c.position ?: ""}", fontSize = 14.sp, modifier = Modifier.weight(1f, fill = false))
                c.stage?.let { Spacer(Modifier.width(6.dp)); Tag(it, Grey) }
                if (suggested) { Spacer(Modifier.width(6.dp)); Tag("最可能", Brand) }
            }
            if (c.why.isNotEmpty()) Text(c.why.joinToString("；"), fontSize = 12.sp, color = Grey)
        }
    }
}
