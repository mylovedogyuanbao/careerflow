package com.yingyue.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yingyue.app.EventBrief
import com.yingyue.app.T
import com.yingyue.app.friendly
import com.yingyue.app.label

/** 当前安装包的界面风格：h = 表盘夜空风（始终深色），f = 温暖安心风（始终浅色），否则 G 方案「曲线图表风」 */
val Night = com.yingyue.app.BuildConfig.STYLE == "h"
val Warm = com.yingyue.app.BuildConfig.STYLE == "f"

// G：深海蓝为主色，墨蓝做重点卡片，浅蓝灰底；H：月光金为主色，夜空蓝底；F：陶土橙为主色，奶油底
val Brand = if (Night) Color(0xFFF6D58E) else if (Warm) Color(0xFFB4531F) else Color(0xFF0E6BA8)
val Ink = if (Warm) Color(0xFF2B2233) else Color(0xFF0B2236)
/** F 的暖色块：杏橙、浅桃、淡紫、豆绿 */
val Apricot = Color(0xFFF4A35E)
val Peach = Color(0xFFFFE3D3)
val Lavender = Color(0xFFE6DEF3)
val Sage = Color(0xFFDDEBDD)
val Cream = Color(0xFFFBF6EF)
val Sand = Color(0xFFF1E8DC)
/** 压在主色上的文字 */
val OnBrand = if (Night) Color(0xFF12132B) else Color.White
/** 深色底上的主色 */
val BrandOnDark = if (Night) Color(0xFFF6D58E) else Color(0xFF7DB8E8)
/** 深色模式下的重点卡片底色 */
val HeroDark = if (Night) Color(0xFF26285A) else Color(0xFF173A57)
val Ok = Color(0xFF1E7A52)
val Amber = Color(0xFF9A5B00)
val AmberDot = Color(0xFFE08A00)
val AmberBg = Color(0xFFFFF1DB)
val Red = Color(0xFFB42318)
val RedDot = Color(0xFFD9483B)
val RedBg = Color(0xFFFDE4E2)
val Grey = if (Night) Color(0xFF9C9BC0) else if (Warm) Color(0xFF85787E) else Color(0xFF5B7185)
val BarLight = if (Night) Color(0xFF2A2C52) else if (Warm) Color(0xFFF1E8DC) else Color(0xFFBBD3E6)
val CurveFill = if (Warm) Color(0xFFFFE3D3) else Color(0xFFCFE4F3)

/** 是否按深色绘制：夜空风始终深色，温暖风始终浅色 */
@Composable
fun isDark(): Boolean = Night || (!Warm && isSystemInDarkTheme())

/** 提示色块：深色模式下改用提亮的文字色和半透明底，避免浅底刺眼、深字看不清 */
@Composable
fun soft(fg: Color, bg: Color): Pair<Color, Color> {
    if (!isDark()) return fg to bg
    val light = when (fg) {
        Amber -> Color(0xFFF2B84B)
        Red -> Color(0xFFFF8A80)
        Brand -> BrandOnDark
        else -> Color(0xFFB9CCDB)
    }
    return light to light.copy(alpha = 0.16f)
}

/** 卡片底色：浅色模式为白，深色模式随主题 */
val Paper: Color @Composable get() = MaterialTheme.colorScheme.surfaceContainerLow

@Composable
fun YingyueTheme(content: @Composable () -> Unit) {
    val scheme = if (Night) darkColorScheme(primary = Brand, onPrimary = OnBrand, secondary = Color(0xFFB8B6F0),
        background = Color(0xFF12132B), surface = Color(0xFF12132B), onSurface = Color(0xFFECEBF7), onBackground = Color(0xFFECEBF7),
        onSurfaceVariant = Color(0xFFA9A8C9), outline = Color(0xFF4A4B78), outlineVariant = Color(0xFF2A2C52),
        surfaceContainer = Color(0xFF1B1C3A), surfaceContainerLow = Color(0xFF1B1C3A), surfaceVariant = Color(0xFF2A2C52),
        secondaryContainer = Color(0xFF34366A), onSecondaryContainer = Color(0xFFF6D58E), primaryContainer = Color(0xFF34366A),
        surfaceContainerHigh = Color(0xFF22244A), surfaceContainerHighest = Color(0xFF2A2C52),
        surfaceContainerLowest = Color(0xFF12132B), surfaceTint = Color.Transparent)
    else if (Warm) lightColorScheme(primary = Brand, onPrimary = Color.White, secondary = Color(0xFF7B68A6), onSurface = Ink,
        onBackground = Ink, onSurfaceVariant = Color(0xFF6E6268), outline = Color(0xFFD9CCBF), outlineVariant = Sand,
        surfaceVariant = Sand, background = Cream, surface = Cream,
        surfaceContainer = Color.White, secondaryContainer = Peach, onSecondaryContainer = Ink, surfaceContainerLow = Color.White,
        primaryContainer = Peach, surfaceContainerHigh = Color.White,
        surfaceContainerHighest = Sand, surfaceContainerLowest = Color.White, surfaceTint = Color.Transparent)
    else if (isSystemInDarkTheme()) darkColorScheme(primary = BrandOnDark, onPrimary = Color(0xFF06243A),
        secondary = Color(0xFF9FC3DE), background = Color(0xFF0B1622), surface = Color(0xFF0B1622),
        surfaceContainer = Color(0xFF12202E), surfaceContainerLow = Color(0xFF12202E), surfaceVariant = Color(0xFF1A2B3B),
        secondaryContainer = Color(0xFF1D3A55), primaryContainer = Color(0xFF1D3A55),
        surfaceContainerHigh = Color(0xFF162636), surfaceContainerHighest = Color(0xFF1A2B3B),
        surfaceContainerLowest = Color(0xFF0B1622), surfaceTint = Color.Transparent)
    else lightColorScheme(primary = Brand, onPrimary = Color.White, secondary = Color(0xFF2D4357), onSurface = Ink,
        onBackground = Ink, surfaceVariant = Color(0xFFEAF0F5), background = Color(0xFFF5F8FB), surface = Color(0xFFF5F8FB),
        surfaceContainer = Color.White, secondaryContainer = Color(0xFFDCEBF6), surfaceContainerLow = Color.White,
        primaryContainer = Color(0xFFDCEBF6), surfaceContainerHigh = Color.White,
        surfaceContainerHighest = Color(0xFFEAF0F5), surfaceContainerLowest = Color.White, surfaceTint = Color.Transparent)
    MaterialTheme(colorScheme = scheme, content = content)
}

/** 圆角白卡片：图表与分组的容器 */
@Composable
fun Panel(modifier: Modifier = Modifier, padding: androidx.compose.ui.unit.Dp = 16.dp, content: @Composable () -> Unit) {
    Column(modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clip(RoundedCornerShape(22.dp))
        .background(Paper).padding(padding)) { content() }
}

/** 页面大标题：小字日期 / 说明 + 大标题 */
@Composable
fun PageHeader(over: String, title: String) {
    Column(Modifier.padding(start = 20.dp, end = 20.dp, top = 20.dp, bottom = 6.dp)) {
        Text(over, fontSize = 14.sp, color = Grey)
        Text(title, fontSize = 28.sp, fontWeight = FontWeight.Bold)
    }
}

/** 简单的加载状态：data / error / loading，refresh() 重新加载。 */
class Loaded<T>(initial: T?) {
    var data by mutableStateOf(initial)
    var error by mutableStateOf<String?>(null)
    var loading by mutableStateOf(false)
    var version by mutableIntStateOf(0)
    fun refresh() { version++ }
}

@Composable
fun <T> rememberLoad(key: Any? = Unit, cached: T? = null, onLoaded: (T) -> Unit = {}, block: suspend () -> T): Loaded<T> {
    val s = remember(key) { Loaded(cached) }
    LaunchedEffect(key, s.version) {
        s.loading = true
        try {
            val v = block()
            s.data = v
            s.error = null
            onLoaded(v)
        } catch (e: Exception) {
            s.error = e.friendly()
        }
        s.loading = false
    }
    return s
}

@Composable
fun <T> LoadBox(s: Loaded<T>, content: @Composable (T) -> Unit) {
    val d = s.data
    Column(Modifier.fillMaxSize()) {
        s.error?.let { ErrorBar(it + if (d != null) "（显示的是上次的数据）" else "") { s.refresh() } }
        when {
            d != null -> content(d)
            s.loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        }
    }
}

@Composable
fun ErrorBar(msg: String, retry: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(RedBg).padding(horizontal = 16.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(msg, color = Red, fontSize = 13.sp, modifier = Modifier.weight(1f))
        TextButton(onClick = retry) { Text("重试") }
    }
}

@Composable
fun SectionTitle(text: String, extra: String? = null) {
    val pad = Modifier.fillMaxWidth().padding(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 6.dp)
    if (extra != null && extra.length > 10) Column(pad) {  // 长说明放到标题下面，避免挤成两行
        Text(text, fontSize = 15.sp, fontWeight = FontWeight.Bold)
        Text(extra, fontSize = 12.sp, color = Grey, modifier = Modifier.padding(top = 2.dp))
    } else Row(pad, verticalAlignment = Alignment.Bottom) {
        Text(text, fontSize = 15.sp, fontWeight = FontWeight.Bold)
        extra?.let { Spacer(Modifier.width(8.dp)); Text(it, fontSize = 12.sp, color = Grey) }
    }
}

@Composable
fun Tag(text: String, fg: Color = Brand, bg: Color = fg.copy(alpha = 0.10f)) {
    Text(text, color = fg, fontSize = 11.sp, maxLines = 1,
        modifier = Modifier.clip(RoundedCornerShape(6.dp)).background(bg).padding(horizontal = 6.dp, vertical = 2.dp))
}

fun statusColor(s: String): Color = when (s) {
    "待确认", "今日进行" -> Amber
    "已截止", "已取消" -> Red
    "已结束" -> Grey
    "已确认" -> Ok
    else -> Brand
}

@Composable
fun EventRow(e: EventBrief, showCountdown: Boolean = false, onClick: () -> Unit) {
    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).clickable(onClick = onClick),
        shape = RoundedCornerShape(18.dp), colors = CardDefaults.cardColors(containerColor = Paper)) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.width(4.dp).height(36.dp).clip(RoundedCornerShape(2.dp)).background(statusColor(e.status)))
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(e.label(), fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false))
                    Tag(e.name)
                    if (e.job_type != "未分类") Tag(e.job_type, Grey)
                }
                Spacer(Modifier.size(4.dp))
                val time = when {
                    e.start_at != null -> T.full(e.start_at)
                    e.end_at != null -> "${T.full(e.end_at)} 前完成"
                    else -> "时间待定"
                }
                Text(time + (e.location?.let { " · $it" } ?: ""), fontSize = 13.sp, color = Grey, maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
                if (e.previous_start != null && e.status != "已取消")
                    Text("已改期（原定 ${T.full(e.previous_start)}）", fontSize = 12.sp, color = Amber)
                if (showCountdown && e.confirm_deadline != null && !e.confirmed)
                    Text("确认截止 ${T.full(e.confirm_deadline)} · ${T.left(e.confirm_deadline)}", fontSize = 12.sp, color = Red)
                if (e.flagged) Text("有推算或存疑的时间，建议核对原文", fontSize = 12.sp, color = Amber)
            }
            Tag(e.status, statusColor(e.status))
        }
    }
}

@Composable
fun Empty(text: String) {
    Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
        Text(text, color = Grey, fontSize = 14.sp)
    }
}
