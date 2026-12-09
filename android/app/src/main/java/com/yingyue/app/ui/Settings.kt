package com.yingyue.app.ui

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.TextButton
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.Spacer
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigation.NavHostController
import com.yingyue.app.Net
import com.yingyue.app.Notifier
import com.yingyue.app.Prefs
import com.yingyue.app.Store
import com.yingyue.app.T
import com.yingyue.app.friendly
import kotlinx.coroutines.launch

@Composable
fun SettingsScreen(nav: NavHostController, store: Store, logout: () -> Unit) {
    val api = Net.api(store)
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val me = rememberLoad { api.me() }
    val mbs = rememberLoad { api.mailboxes() }
    val stats = rememberLoad { api.stats() }
    var confirmDelete by remember { mutableStateOf(false) }
    var unbindId by remember { mutableStateOf<Int?>(null) }
    var pwDialog by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<String?>(null) }
    fun prefs(p: Prefs) = scope.launch { try { me.data = api.updateMe(p) } catch (e: Exception) { err = e.friendly() } }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        val name = me.data?.email ?: store.username ?: ""
        Row(Modifier.padding(start = 20.dp, end = 20.dp, top = 22.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(52.dp).clip(androidx.compose.foundation.shape.CircleShape).background(Brand), contentAlignment = Alignment.Center) {
                Text(name.take(1).uppercase(), color = OnBrand, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            }
            Spacer(Modifier.width(14.dp))
            Column {
                Text(name, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                Text((if (me.data?.email != null) "登录邮箱" else "账号") + (me.data?.mode?.let { " · " + mapOf("campus" to "只校招", "intern" to "只实习", "both" to "校招加实习")[it] } ?: ""),
                    fontSize = 12.sp, color = Grey)
            }
        }
        stats.data?.let { st ->
            Panel {
                Row(Modifier.fillMaxWidth()) {
                    Text("近 ${st.counts.size} 天整理的招聘通知", fontSize = 13.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                    Text("共 ${st.total} 封", fontSize = 13.sp, color = Brand, fontWeight = FontWeight.Bold)
                }
                Spacer(Modifier.height(10.dp))
                DailyBars(st.counts)
                if (st.skipped > 0) Text("另有 ${st.skipped} 封无关邮件已自动跳过", fontSize = 11.sp, color = Grey, modifier = Modifier.padding(top = 6.dp))
            }
        }
        err?.let { ErrorBar(it) { err = null } }

        SectionTitle("接收招聘邮件的邮箱", "可以绑定多个")
        val login = me.data?.email
        Panel(padding = 4.dp) {
        mbs.data?.forEach { m ->
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(m.address)
                        if (login != null && m.address.equals(login, ignoreCase = true)) { Spacer(Modifier.width(6.dp)); Tag("登录邮箱") }
                    }
                    Text(if (m.state == "ok") "正常 · 上次同步 ${T.full(m.last_sync_at)}" else (m.last_error ?: m.state),
                        fontSize = 12.sp, color = if (m.state == "ok") Grey else Red)
                }
                TextButton({ unbindId = m.id }) { Text("解绑") }
            }
        }
        if (mbs.data?.isEmpty() == true) Text("还没有绑定邮箱。绑定后，招聘邮件（包括垃圾邮件里的）会自动整理。", fontSize = 13.sp,
            color = Grey, modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
        if (login != null && mbs.data != null && mbs.data!!.none { it.address.equals(login, ignoreCase = true) })
            Row(Modifier.fillMaxWidth().clickable { nav.navigate("bind?address=" + android.net.Uri.encode(login)) }
                .padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(if (mbs.data!!.isEmpty()) "用登录邮箱接收招聘邮件" else "把登录邮箱也用于接收", color = Brand)
                    Text(login, fontSize = 12.sp, color = Grey)
                }
                Text("绑定", color = Brand)
            }
        Row(Modifier.fillMaxWidth().clickable { nav.navigate("bind") }.padding(horizontal = 16.dp, vertical = 14.dp)) {
            Text("＋ 绑定新邮箱", color = Brand, fontWeight = FontWeight.Bold)
        }
        }

        SectionTitle("求职模式", "只影响默认显示和普通提醒，冲突检测始终覆盖全部")
        me.data?.let { u ->
            Panel(padding = 12.dp) { Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("campus" to "只校招", "intern" to "只实习", "both" to "校招加实习").forEach { (k, v) ->
                    FilterChip(u.mode == k, { prefs(Prefs(mode = k)) }, label = { Text(v) })
                }
            } }
            SectionTitle("提醒")
            Panel { Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("提醒同时发到邮箱")
                    Text("测试版尚未接入推送，App 在后台时提醒可能延迟；开启后紧急和事项提醒会同时发一封邮件到你绑定的邮箱",
                        fontSize = 12.sp, color = Grey)
                }
                Spacer(Modifier.width(8.dp))
                Switch(u.email_reminder, { prefs(Prefs(email_reminder = it)) })
            } }
            SectionTitle("每日简报")
            Panel(padding = 12.dp) { Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(7 to "7:00", 8 to "8:00", 9 to "9:00", -1 to "关闭").forEach { (h, v) ->
                    FilterChip(u.brief_hour == h, { prefs(Prefs(brief_hour = h)) }, label = { Text(v) })
                }
            } }
            SectionTitle("代拟邮件的署名", "助手拟写改期申请、确认回复时用在落款")
            var sign by remember(u.sign_name) { mutableStateOf(u.sign_name ?: "") }
            Panel(padding = 12.dp) { Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(sign, { sign = it.take(32) }, singleLine = true, placeholder = { Text("如：张三 · 某某大学计算机学院") },
                    modifier = Modifier.weight(1f))
                TextButton({ prefs(Prefs(sign_name = sign.trim())) }, enabled = sign.trim() != (u.sign_name ?: "")) { Text("保存") }
            } }
        }
        SectionTitle("更多")
        Panel(padding = 0.dp) {
        Row(Modifier.fillMaxWidth().clickable {
            ctx.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, ctx.packageName))
        }.padding(16.dp)) {
            Column(Modifier.weight(1f)) {
                Text("通知权限与分类")
                Text(if (Notifier.canNotify(ctx)) "已允许 · 紧急、事项、普通三类可分别关闭" else "未允许：提醒只能在打开 App 时看到",
                    fontSize = 12.sp, color = if (Notifier.canNotify(ctx)) Grey else Red)
            }
        }
        HorizontalDivider(color = MaterialTheme.colorScheme.surfaceVariant)
        Row(Modifier.fillMaxWidth().clickable { nav.navigate("status") }.padding(16.dp)) { Text("接入状态与即将发出的提醒") }
        HorizontalDivider(color = MaterialTheme.colorScheme.surfaceVariant)
        Row(Modifier.fillMaxWidth().clickable { nav.navigate("review") }.padding(16.dp)) { Text("待核实的通知") }
        }
        Panel(padding = 0.dp) {
        Row(Modifier.fillMaxWidth().clickable { confirmDelete = true }.padding(16.dp)) { Text("删除全部云端数据", color = Red) }
        HorizontalDivider(color = MaterialTheme.colorScheme.surfaceVariant)
        Row(Modifier.fillMaxWidth().clickable { pwDialog = true }.padding(16.dp)) { Text("修改密码") }
        HorizontalDivider(color = MaterialTheme.colorScheme.surfaceVariant)
        Row(Modifier.fillMaxWidth().clickable {
            scope.launch { runCatching { api.logout() }; logout() }  // 云端作废令牌；断网时也照常退出
        }.padding(16.dp)) { Text("退出登录", color = Red) }
        }
        Text("应约 测试版 0.1 · 演示与试用数据请勿用于其他用途", fontSize = 11.sp, color = Grey, modifier = Modifier.padding(16.dp))
    }

    if (confirmDelete) AlertDialog(onDismissRequest = { confirmDelete = false },
        title = { Text("删除全部云端数据？") },
        text = { Text("将停止同步并删除账号、邮箱授权码、全部通知原文和事项，无法恢复。") },
        confirmButton = { TextButton({
            confirmDelete = false
            scope.launch { try { api.deleteAll(); logout() } catch (e: Exception) { err = e.friendly() } }
        }) { Text("删除", color = Red) } },
        dismissButton = { TextButton({ confirmDelete = false }) { Text("取消") } })

    if (pwDialog) {
        var old by remember { mutableStateOf("") }
        var new by remember { mutableStateOf("") }
        var msg by remember { mutableStateOf<String?>(null) }
        AlertDialog(onDismissRequest = { pwDialog = false }, title = { Text("修改密码") },
            text = {
                Column {
                    OutlinedTextField(old, { old = it }, label = { Text("原密码") }, singleLine = true,
                        visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation())
                    OutlinedTextField(new, { new = it }, label = { Text("新密码（至少 6 位）") }, singleLine = true,
                        visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation())
                    Text("修改后，其他设备上的登录会失效。忘记原密码可退出后用「忘记密码」重置。", fontSize = 12.sp, color = Grey)
                    msg?.let { Text(it, fontSize = 12.sp, color = Red) }
                }
            },
            confirmButton = { TextButton({
                scope.launch {
                    try { api.changePassword(com.yingyue.app.PwChange(old, new)); pwDialog = false; err = null }
                    catch (e: Exception) { msg = e.friendly() }
                }
            }, enabled = old.isNotEmpty() && new.length >= 6) { Text("确定") } },
            dismissButton = { TextButton({ pwDialog = false }) { Text("取消") } })
    }

    unbindId?.let { id ->
        AlertDialog(onDismissRequest = { unbindId = null },
            title = { Text("解绑邮箱") },
            text = { Text("解绑即撤回同意：立即停止同步并删除授权码。是否同时删除来自这个邮箱的通知原文？") },
            confirmButton = { TextButton({
                unbindId = null
                scope.launch { try { api.unbind(id, true); mbs.refresh() } catch (e: Exception) { err = e.friendly() } }
            }) { Text("解绑并删除原文", color = Red) } },
            dismissButton = { TextButton({
                unbindId = null
                scope.launch { try { api.unbind(id, false); mbs.refresh() } catch (e: Exception) { err = e.friendly() } }
            }) { Text("只解绑") } })
    }
}

@Composable
fun StatusScreen(nav: NavHostController, store: Store) {
    val api = Net.api(store)
    val ctx = LocalContext.current
    val s = rememberLoad { api.status() }
    val up = rememberLoad { api.upcomingReminders() }
    Scaffold(topBar = { BackBar(nav, "接入状态") }) { pad ->
        Column(Modifier.padding(pad)) {
            LoadBox(s) { st ->
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                    SectionTitle("邮箱")
                    if (st.mailboxes.isEmpty()) StatusLine("未绑定", false, "可以用分享导入代替")
                    st.mailboxes.forEach {
                        StatusLine(it.address, it.state == "ok",
                            if (it.state == "ok") "上次同步 ${T.full(it.last_sync_at)}" else (it.last_error ?: it.state))
                    }
                    SectionTitle("大模型")
                    StatusLine(st.llm.name.ifBlank { "大模型服务" }, st.llm.ok, st.llm.note)
                    SectionTitle("提醒送达")
                    StatusLine("通知权限", Notifier.canNotify(ctx), if (Notifier.canNotify(ctx)) "已允许" else "未允许，请在“我的”中开启")
                    StatusLine("推送", st.push.ok, st.push.note)
                    StatusLine("邮件提醒", st.email_reminder, if (st.email_reminder) "已开启" else "未开启")
                    StatusLine("上次拉取", true, if (store.lastPull > 0) java.time.Instant.ofEpochMilli(store.lastPull)
                        .atZone(T.zone).toLocalDateTime().toString().replace("T", " ").take(16) else "尚未拉取")
                    SectionTitle("即将发出的提醒")
                    val list = up.data.orEmpty()
                    if (list.isEmpty()) Empty("暂无")
                    list.forEach { r ->
                        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)) {
                            Text("${T.full(r.due_at)} · ${r.title}", fontSize = 14.sp, color = if (r.muted) Grey else Color.Unspecified)
                            Text(r.body + if (r.muted) "（当前求职模式下不推送）" else "", fontSize = 12.sp, color = Grey)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun StatusLine(name: String, ok: Boolean, note: String) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Tag(if (ok) "正常" else "注意", if (ok) Brand else Amber)
        Column(Modifier.padding(start = 10.dp)) {
            Text(name, fontSize = 14.sp)
            Text(note, fontSize = 12.sp, color = Grey)
        }
    }
}
