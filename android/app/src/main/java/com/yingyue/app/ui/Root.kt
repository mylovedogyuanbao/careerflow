package com.yingyue.app.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Today
import androidx.compose.material.icons.filled.ViewTimeline
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.AlertDialog
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import com.yingyue.app.BindReq
import com.yingyue.app.Cred
import com.yingyue.app.MainActivity
import com.yingyue.app.Net
import com.yingyue.app.Notifier
import com.yingyue.app.Store
import com.yingyue.app.friendly
import kotlinx.coroutines.launch

@Composable
fun AppRoot(act: MainActivity) {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    var loggedIn by remember { mutableStateOf(store.token != null) }
    if (!loggedIn) {
        LoginScreen(store) { loggedIn = true }
        return
    }
    val nav = rememberNavController()
    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= 33 && !store.askedNotify) {
            store.askedNotify = true
            permLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
    val openEvent by act.openEvent
    val openCard by act.openCard
    val shared by act.sharedText
    val sharedImage by act.sharedImage
    LaunchedEffect(openEvent) { openEvent?.let { nav.navigate("event/$it"); act.openEvent.value = null } }
    LaunchedEffect(openCard) { openCard?.let { nav.navigate("card/$it"); act.openCard.value = null } }
    LaunchedEffect(shared, sharedImage) { if (shared != null || sharedImage != null) nav.navigate("import") }

    val ctxStore = store
    NavHost(nav, startDestination = "home") {
        composable("home") { Home(nav, ctxStore) { store.clear(); loggedIn = false } }
        composable("event/{id}", listOf(navArgument("id") { type = NavType.IntType })) {
            EventScreen(nav, ctxStore, it.arguments!!.getInt("id"))
        }
        composable("job/{id}", listOf(navArgument("id") { type = NavType.IntType })) {
            JobScreen(nav, ctxStore, it.arguments!!.getInt("id"))
        }
        composable("notice/{id}", listOf(navArgument("id") { type = NavType.IntType })) {
            NoticeScreen(nav, ctxStore, it.arguments!!.getInt("id"))
        }
        composable("review") { ReviewScreen(nav, ctxStore) }
        composable("bind?address={address}", listOf(navArgument("address") { type = NavType.StringType; nullable = true })) {
            BindScreen(nav, ctxStore, it.arguments?.getString("address"))
        }
        composable("import") {
            ImportScreen(nav, ctxStore, act.sharedText.value, act.sharedImage.value) {
                act.sharedText.value = null; act.sharedImage.value = null
            }
        }
        composable("card/{id}", listOf(navArgument("id") { type = NavType.IntType })) {
            CardScreen(nav, ctxStore, it.arguments!!.getInt("id"))
        }
        composable("web/{event}?url={url}", listOf(navArgument("event") { type = NavType.IntType },
            navArgument("url") { type = NavType.StringType })) {
            WebScreen(nav, ctxStore, it.arguments!!.getString("url") ?: "", it.arguments!!.getInt("event"))
        }
        composable("status") { StatusScreen(nav, ctxStore) }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BackBar(nav: NavHostController, title: String, actions: @Composable () -> Unit = {}) {
    TopAppBar(title = { Text(title) }, navigationIcon = {
        IconButton(onClick = { nav.popBackStack() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "返回") }
    }, actions = { actions() })
}

@Composable
fun Home(nav: NavHostController, store: Store, logout: () -> Unit) {
    var tab by rememberSaveable { mutableStateOf(0) }
    // 登录后问一次：是否把登录邮箱用作接收招聘邮件的邮箱（每个账号只问一次，之后可在「我的」里随时绑定）
    var askBind by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {
        runCatching { Net.api(store).me() }.getOrNull()?.let { me ->
            val e = me.email
            if (e != null && !me.login_mailbox_bound && me.mailbox_count == 0 && store.askedBindFor != e) askBind = e
        }
    }
    askBind?.let { e ->
        AlertDialog(onDismissRequest = { store.askedBindFor = e; askBind = null },
            title = { Text("用登录邮箱接收招聘邮件？") },
            text = { Text("应约可以帮你整理 $e 里的招聘邮件（包括垃圾邮件里的）。需要你在邮箱设置里开启 IMAP/SMTP 并生成授权码。\n\n" +
                "也可以以后在「我的 → 邮箱」里绑定，或绑定其他邮箱。") },
            confirmButton = { TextButton({
                store.askedBindFor = e; askBind = null
                nav.navigate("bind?address=" + android.net.Uri.encode(e))
            }) { Text("去绑定") } },
            dismissButton = { TextButton({ store.askedBindFor = e; askBind = null }) { Text("以后再说") } })
    }
    val tabs = listOf("今日" to Icons.Filled.Today, "进度线" to Icons.Filled.ViewTimeline,
        "日历" to Icons.Filled.CalendarMonth, "我的" to Icons.Filled.Person)
    Scaffold(bottomBar = {
        if (Warm) {
            // 温暖风：悬浮的深色胶囊导航，选中项是奶油色小胶囊
            Box(Modifier.navigationBarsPadding().padding(horizontal = 12.dp, vertical = 8.dp)) {
                NavigationBar(Modifier.clip(androidx.compose.foundation.shape.RoundedCornerShape(32.dp)), containerColor = Ink,
                    tonalElevation = 0.dp, windowInsets = androidx.compose.foundation.layout.WindowInsets(0)) {
                    tabs.forEachIndexed { i, (name, icon) ->
                        NavigationBarItem(selected = tab == i, onClick = { tab = i }, icon = { Icon(icon, name) }, label = { Text(name) },
                            colors = androidx.compose.material3.NavigationBarItemDefaults.colors(selectedIconColor = Ink,
                                selectedTextColor = Cream, indicatorColor = Cream, unselectedIconColor = Color(0xFFCFC4C8),
                                unselectedTextColor = Color(0xFFCFC4C8)))
                    }
                }
            }
        } else NavigationBar(containerColor = Paper, tonalElevation = 0.dp) {
            tabs.forEachIndexed { i, (name, icon) ->
                NavigationBarItem(selected = tab == i, onClick = { tab = i }, icon = { Icon(icon, name) }, label = { Text(name) },
                    colors = androidx.compose.material3.NavigationBarItemDefaults.colors(selectedIconColor = Brand,
                        selectedTextColor = Brand, indicatorColor = androidx.compose.material3.MaterialTheme.colorScheme.secondaryContainer))
            }
        }
    }) { pad ->
        Column(Modifier.padding(pad)) {
            when (tab) {
                0 -> TodayScreen(nav, store)
                1 -> JobsScreen(nav, store)
                2 -> CalendarScreen(nav, store)
                else -> SettingsScreen(nav, store, logout)
            }
        }
    }
}

/** 登录、注册、找回密码：账号即登录邮箱，注册与找回密码凭邮箱验证码 */
@Composable
fun LoginScreen(store: Store, done: () -> Unit) {
    val scope = rememberCoroutineScope()
    var mode by remember { mutableStateOf("login") }  // login / register / reset
    var email by remember { mutableStateOf(store.username ?: "") }
    var pw by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var wait by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<String?>(null) }
    var info by remember { mutableStateOf<String?>(null) }
    val emailOk = Regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$").matches(email.trim())
    LaunchedEffect(wait) { if (wait > 0) { kotlinx.coroutines.delay(1000); wait -= 1 } }
    fun run(block: suspend () -> Unit) {
        busy = true; err = null
        scope.launch {
            try { block() } catch (e: Exception) { err = e.friendly() }
            busy = false
        }
    }
    fun finish(r: com.yingyue.app.AuthResp) {
        store.token = r.token
        store.username = r.user.email ?: r.user.username
        done()
    }
    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()).padding(28.dp),
            verticalArrangement = Arrangement.Center) {
            Spacer(Modifier.height(60.dp))
            Text("应约", fontSize = 34.sp, fontWeight = FontWeight.Bold, color = Brand)
            Text(when (mode) { "register" -> "用邮箱注册"; "reset" -> "找回密码"; else -> "招聘通知，不再错过" }, color = Grey)
            Spacer(Modifier.height(28.dp))
            OutlinedTextField(email, { email = it }, label = { Text(if (mode == "login") "邮箱" else "邮箱（将收到验证码）") },
                singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), modifier = Modifier.fillMaxWidth())
            if (mode != "login") Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(code, { code = it.filter(Char::isDigit).take(6) }, label = { Text("验证码") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.weight(1f))
                Spacer(Modifier.width(8.dp))
                OutlinedButton({
                    run {
                        val r = Net.api(store).sendCode(com.yingyue.app.CodeReq(email.trim(), mode))
                        wait = r.cooldown
                        info = r.message + (r.dev_code?.let { "（开发模式验证码：$it）" } ?: "，10 分钟内有效；没收到请看看垃圾邮件")
                    }
                }, enabled = !busy && emailOk && wait == 0) { Text(if (wait > 0) "${wait} 秒" else "获取验证码") }
            }
            OutlinedTextField(pw, { pw = it }, label = { Text(if (mode == "login") "密码" else "设置密码（至少 6 位）") }, singleLine = true,
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), modifier = Modifier.fillMaxWidth())
            info?.let { Text(it, color = Brand, fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp)) }
            err?.let { Text(it, color = Red, fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp)) }
            Spacer(Modifier.height(16.dp))
            when (mode) {
                "login" -> {
                    Button({ run { finish(Net.api(store).login(Cred(email.trim(), pw))) } },
                        enabled = !busy && email.trim().length >= 2 && pw.isNotEmpty(), modifier = Modifier.fillMaxWidth()) { Text("登录") }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        TextButton({ mode = "register"; err = null; info = null }) { Text("没有账号？用邮箱注册") }
                        TextButton({ mode = "reset"; err = null; info = null }) { Text("忘记密码") }
                    }
                }
                else -> {
                    Button({
                        run {
                            val req = com.yingyue.app.RegisterReq(email.trim(), code, pw)
                            finish(if (mode == "register") Net.api(store).register(req) else Net.api(store).resetPassword(req))
                        }
                    }, enabled = !busy && emailOk && code.length == 6 && pw.length >= 6, modifier = Modifier.fillMaxWidth()) {
                        Text(if (mode == "register") "注册并登录" else "重设密码并登录")
                    }
                    TextButton({ mode = "login"; err = null; info = null }) { Text("返回登录") }
                }
            }
        }
    }
}

@Composable
fun BindScreen(nav: NavHostController, store: Store, prefill: String? = null) {
    val scope = rememberCoroutineScope()
    val api = Net.api(store)
    val consent = rememberLoad { api.consent() }
    var agreed by remember { mutableStateOf(false) }
    var address by remember { mutableStateOf(prefill ?: "") }
    var code by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<String?>(null) }
    Scaffold(topBar = { BackBar(nav, if (prefill != null) "把登录邮箱用于收信" else "绑定邮箱") }) { pad ->
        LoadBox(consent) { c ->
            Column(Modifier.padding(pad).imePadding().verticalScroll(rememberScrollState()).padding(16.dp)) {
                Text("第一步：阅读并单独同意", fontWeight = FontWeight.SemiBold)
                Surface(color = MaterialTheme.colorScheme.surfaceVariant, shape = MaterialTheme.shapes.medium,
                    modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
                    Text(c.text, fontSize = 13.sp, lineHeight = 20.sp, modifier = Modifier.padding(12.dp))
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(agreed, { agreed = it })
                    Text("我已阅读并同意上述说明（版本 ${c.version}）", fontSize = 13.sp)
                }
                if (agreed) {
                    Spacer(Modifier.height(12.dp))
                    Text("第二步：填写邮箱和授权码", fontWeight = FontWeight.SemiBold)
                    Text("授权码不是登录密码。QQ 邮箱：设置 → 账号 → 开启 IMAP/SMTP 服务 → 生成授权码；" +
                        "网易 163/126：设置 → POP3/SMTP/IMAP → 开启 IMAP/SMTP → 新增授权密码；高校邮箱以学校帮助页为准。",
                        fontSize = 12.sp, color = Grey, lineHeight = 18.sp)
                    OutlinedTextField(address, { address = it }, label = { Text("邮箱地址") }, singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), modifier = Modifier.fillMaxWidth())
                    OutlinedTextField(code, { code = it }, label = { Text("授权码") }, singleLine = true,
                        visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth())
                    err?.let { Text(it, color = Red, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp)) }
                    Spacer(Modifier.height(12.dp))
                    Button({
                        busy = true; err = null
                        scope.launch {
                            try {
                                api.bind(BindReq(address.trim(), code.trim(), c.version))
                                nav.popBackStack()
                            } catch (e: Exception) { err = e.friendly() }
                            busy = false
                        }
                    }, enabled = !busy && "@" in address && code.length >= 4, modifier = Modifier.fillMaxWidth()) {
                        Text(if (busy) "正在试连…" else "试连并绑定")
                    }
                    Text("绑定后会回溯最近 30 天的邮件，之后每 2 分钟检查一次新邮件。", fontSize = 12.sp, color = Grey,
                        modifier = Modifier.padding(top = 8.dp))
                }
            }
        }
    }
}

@Composable
fun ImportScreen(nav: NavHostController, store: Store, initial: String?, initialImage: android.net.Uri?, consumed: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var text by remember { mutableStateOf(initial ?: "") }
    var image by remember { mutableStateOf(initialImage) }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { consumed() }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri -> if (uri != null) image = uri }
    Scaffold(topBar = { BackBar(nav, "导入通知") }) { pad ->
        Column(Modifier.padding(pad).imePadding().verticalScroll(rememberScrollState()).padding(16.dp)) {
            Text("把短信、邮件或聊天里的招聘通知文字粘贴到这里，或选一张截图（也可以在其他应用里选择“分享 → 应约”）。" +
                "导入的文字或截图会发送到云端，由大模型整理成事项；截图识别出文字后不保存图片。", fontSize = 13.sp, color = Grey, lineHeight = 19.sp)
            if (image == null) {
                OutlinedTextField(text, { text = it }, label = { Text("通知原文") },
                    modifier = Modifier.fillMaxWidth().height(240.dp).padding(top = 8.dp))
                OutlinedButton({ picker.launch(androidx.activity.result.PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) { Text("改为选择截图") }
            } else {
                Text("已选择一张截图", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 12.dp))
                TextButton({ image = null }) { Text("改为粘贴文字") }
            }
            msg?.let { Text(it, color = if (it.startsWith("已")) Brand else Red, fontSize = 13.sp, lineHeight = 19.sp, modifier = Modifier.padding(top = 6.dp)) }
            Button({
                busy = true; msg = null
                scope.launch {
                    try {
                        val img = image
                        if (img != null) {
                            val data = com.yingyue.app.Images.dataUrl(ctx, img)
                            val r = Net.api(store).importImage(com.yingyue.app.ImageReq(data))
                            msg = "已识别并提交，整理好后会出现在今日和进度线中。识别到的文字：\n" + r.text.take(300)
                            image = null
                        } else {
                            Net.api(store).importText(com.yingyue.app.ShareReq(text.trim()))
                            msg = "已提交，整理好后会出现在今日和进度线中（约 10 秒）"
                            text = ""
                        }
                    } catch (e: Exception) { msg = e.friendly() }
                    busy = false
                }
            }, enabled = !busy && (image != null || text.trim().length >= 4), modifier = Modifier.fillMaxWidth().padding(top = 12.dp)) {
                Text(if (busy) (if (image != null) "识别中…" else "提交中…") else "导入")
            }
        }
    }
}

fun notifyPullNow(ctx: android.content.Context) = Notifier.pullOnce(ctx)
