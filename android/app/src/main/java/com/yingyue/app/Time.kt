package com.yingyue.app

import java.time.Duration
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** 时间显示：云端返回带时区的 ISO 8601，一律按北京时间显示。 */
object T {
    val zone: ZoneId = ZoneId.of("Asia/Shanghai")
    private val weekdays = listOf("周一", "周二", "周三", "周四", "周五", "周六", "周日")

    fun parse(s: String?): OffsetDateTime? = s?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }

    fun today(): LocalDate = LocalDate.now(zone)

    /** 12月9日 周三 10:00；今天、明天单独标出 */
    fun full(s: String?): String {
        val t = parse(s)?.atZoneSameInstant(zone) ?: return "时间待定"
        val d = t.toLocalDate()
        val day = when (d) {
            today() -> "今天"
            today().plusDays(1) -> "明天"
            else -> "${t.monthValue}月${t.dayOfMonth}日 ${weekdays[t.dayOfWeek.value - 1]}"
        }
        return "$day ${t.format(DateTimeFormatter.ofPattern("HH:mm"))}"
    }

    fun hm(s: String?): String = parse(s)?.atZoneSameInstant(zone)?.format(DateTimeFormatter.ofPattern("HH:mm")) ?: ""

    fun date(s: String?): LocalDate? = parse(s)?.atZoneSameInstant(zone)?.toLocalDate()

    /** 截止倒计时：还剩 5 小时 / 还剩 2 天 / 已截止 */
    fun left(s: String?): String {
        val t = parse(s) ?: return ""
        val d = Duration.between(OffsetDateTime.now(zone), t)
        if (d.isNegative) return "已截止"
        val h = d.toHours()
        return when {
            h < 1 -> "还剩 ${d.toMinutes()} 分钟"
            h < 48 -> "还剩 $h 小时"
            else -> "还剩 ${h / 24} 天"
        }
    }

    fun weekday(d: LocalDate) = weekdays[d.dayOfWeek.value - 1]
}

/** 事项的显示名：公司·岗位 环节 */
fun EventBrief.label() = "$company${position?.let { "·$it" } ?: ""}"

val FIELD_NAMES = mapOf(
    "company" to "公司", "position" to "岗位", "stage" to "环节", "start_at" to "开始时间", "latest_entry_at" to "最晚入场",
    "end_at" to "结束/完成截止", "confirm_method" to "确认方式", "confirm_url" to "确认链接", "confirm_deadline" to "确认截止",
    "reschedule_rule" to "改期规则", "contact" to "联系渠道", "location" to "地点/链接", "prep_items" to "准备事项",
    "notice_type" to "通知类型", "job_type" to "岗位类型", "cancelled" to "已取消", "confirmed" to "已确认",
)
