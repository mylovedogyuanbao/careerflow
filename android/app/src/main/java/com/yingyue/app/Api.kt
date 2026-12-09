package com.yingyue.app

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.HttpException
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import java.util.UUID
import java.util.concurrent.TimeUnit

// ---------- 数据结构（与云端 /api/v1 对应） ----------

@Serializable data class Me(val id: Int, val username: String, val mode: String, val email_reminder: Boolean,
                            val sign_name: String? = null, val brief_hour: Int = 8, val email: String? = null,
                            val login_mailbox_bound: Boolean = false, val mailbox_count: Int = 0)
@Serializable data class AuthResp(val token: String, val user: Me)
/** account：登录邮箱（早期账号也可填用户名） */
@Serializable data class Cred(val account: String, val password: String)
@Serializable data class CodeReq(val email: String, val purpose: String)
@Serializable data class CodeResp(val ok: Boolean = true, val cooldown: Int = 60, val message: String = "", val dev_code: String? = null)
@Serializable data class RegisterReq(val email: String, val code: String, val password: String)
@Serializable data class PwChange(val old_password: String, val new_password: String)
@Serializable data class Prefs(val mode: String? = null, val email_reminder: Boolean? = null, val sign_name: String? = null,
                               val brief_hour: Int? = null)
@Serializable data class Consent(val version: String, val text: String)
@Serializable data class BindReq(val address: String, val auth_code: String, val consent_version: String, val imap_host: String? = null)
@Serializable data class Mailbox(val id: Int, val address: String, val state: String, val last_sync_at: String? = null,
                                 val last_error: String? = null, val consent_at: String? = null)
@Serializable data class ShareReq(val text: String)
@Serializable data class Created(val id: Int, val state: String)
@Serializable data class Ok(val ok: Boolean = true)

@Serializable data class EventBrief(
    val id: Int, val job_id: Int, val company: String, val position: String? = null, val stage: String,
    val job_type: String = "未分类", val status: String, val start_at: String? = null, val end_at: String? = null,
    val confirm_deadline: String? = null, val confirm_method: String? = null, val confirmed: Boolean = false,
    val location: String? = null, val confidence: String = "中", val flagged: Boolean = false,
    val previous_start: String? = null, val confirm_url: String? = null, val round: String? = null,
) {
    /** 显示用的环节名：有轮次写轮次（二面、HR面），没有写环节（笔试） */
    val name: String get() = round ?: stage
}

@Serializable data class NoticeBrief(
    val id: Int, val source: String, val folder: String? = null, val sender: String? = null, val subject: String? = null,
    val received_at: String? = null, val state: String, val relevance_by: String? = null,
    val review_reasons: List<String> = emptyList(),
)

@Serializable data class ChangeItem(val field: String, val old: String? = null, val new: String? = null, val by: String, val at: String? = null)
@Serializable data class ConflictOther(val kind: String, val other: EventBrief)

@Serializable data class EventFull(
    val id: Int, val job_id: Int, val company: String, val position: String? = null, val stage: String,
    val job_type: String = "未分类", val status: String, val start_at: String? = null, val end_at: String? = null,
    val confirm_deadline: String? = null, val confirm_method: String? = null, val confirmed: Boolean = false,
    val location: String? = null, val confidence: String = "中", val previous_start: String? = null,
    val latest_entry_at: String? = null, val confirm_url: String? = null, val reschedule_rule: String? = null,
    val contact: String? = null, val prep_items: List<String> = emptyList(),
    val evidence: Map<String, String> = emptyMap(), val flags: Map<String, List<String>> = emptyMap(),
    val cancelled: Boolean = false, val notices: List<NoticeBrief> = emptyList(),
    val changes: List<ChangeItem> = emptyList(), val conflicts: List<ConflictOther> = emptyList(),
    val awaiting_new: Boolean = false, val followup_at: String? = null, val reschedule_requested_at: String? = null,
    val cards: List<CardItem> = emptyList(), val agent: List<AgentBrief> = emptyList(),
    val confirm_draft: ConfirmDraft? = null, val round: String? = null,
) {
    val name: String get() = round ?: stage
}
/** 去确认卡：拟好的确认回复（missing 不为空表示还有要补的内容，如署名） */
@Serializable data class ConfirmDraft(val to: String, val subject: String, val body: String,
                                      val in_reply_to: String? = null, val missing: String? = null)
@Serializable data class ConfirmReplyReq(val subject: String? = null, val body: String? = null)

// ---------- 卡片与智能体 ----------

@Serializable data class CardSide(
    val event_id: Int, val company: String, val position: String? = null, val stage: String, val status: String = "",
    val start: String? = null, val end: String? = null, val confirm_deadline: String? = null,
    val reschedule_rule: String? = null, val contact: String? = null, val confirm_method: String? = null,
)
@Serializable data class CardOption(val key: String, val label: String, val detail: String = "")
@Serializable data class CardPayload(
    val summary: String = "", val sides: List<CardSide> = emptyList(), val options: List<CardOption> = emptyList(),
    val to: String? = null, val subject: String? = null, val body: String? = null, val purpose: String? = null,
)
@Serializable data class CardItem(
    val id: Int, val kind: String, val title: String, val state: String, val payload: CardPayload = CardPayload(),
    val result: String? = null, val deadline: String? = null, val created_at: String? = null,
    val event: EventBrief? = null, val run_id: Int? = null,
)
@Serializable data class AgentBrief(val id: Int, val trigger: String, val state: String, val summary: String? = null, val at: String? = null)
@Serializable data class CardAnswer(val choice: String? = null, val text: String? = null)
@Serializable data class Approve(val subject: String? = null, val body: String? = null)
@Serializable data class ApproveResp(val sent: Boolean, val simulated: Boolean = false, val card: CardItem)
@Serializable data class HelpReq(val text: String)
@Serializable data class RunState(val id: Int, val state: String, val state_text: String = "", val summary: String? = null,
                                  val wait_card_id: Int? = null, val reason: String? = null)
@Serializable data class ImageReq(val image: String)
@Serializable data class ImageResp(val id: Int, val state: String, val text: String = "")
@Serializable data class PageReq(val url: String, val text: String)
@Serializable data class PageResp(val summary: String, val changed: List<String> = emptyList())

@Serializable data class Job(
    val id: Int, val company: String, val position: String? = null, val job_type: String = "未分类",
    val stage: String? = null, val result: String? = null, val in_mode: Boolean = true,
    val updated_at: String? = null, val first_at: String? = null, val last_at: String? = null, val next: EventBrief? = null,
    val events: List<EventBrief> = emptyList(), val notices: List<NoticeBrief> = emptyList(),
    val stages: List<String> = emptyList(),  // 实际经历过的阶段（有事项或通知），统计图按大类计数用
    val steps: List<JobStep> = emptyList(),  // 这家公司实际走过的每一步，按时间排；不预设总步数
) {
    /** 已经走过的步骤（不含取消的）有几步 */
    val walked: Int get() = steps.count { !it.cancelled }
    fun reached(st: String): Boolean = st in stages || st == stage || (st == "Offer" && result == "Offer")
}
/** 岗位的一步：一个事项（一面、笔试……），或一封没落成事项的通知（如网申确认） */
@Serializable data class JobStep(
    val event_id: Int? = null, val stage: String, val round: String? = null, val label: String,
    val time: String? = null, val time_kind: String = "none", val status: String = "",
    val cancelled: Boolean = false, val previous_start: String? = null,
) {
    /** 已过去：结束了、截止了，或只是一封已收到的通知 */
    val done: Boolean get() = status in setOf("已结束", "已截止", "已收到")
}
@Serializable data class JobPatch(val job_type: String)
/** 「我的」页图表：近 N 天每天整理出的招聘通知数、自动跳过的无关邮件数 */
@Serializable data class Stats(val start: String, val counts: List<Int> = emptyList(), val total: Int = 0, val skipped: Int = 0)

@Serializable data class NoticeFull(
    val id: Int, val source: String, val folder: String? = null, val sender: String? = null, val subject: String? = null,
    val received_at: String? = null, val state: String, val relevance_by: String? = null,
    val review_reasons: List<String> = emptyList(), val body: String? = null, val relevance_reason: String? = null,
    val job_id: Int? = null, val event_id: Int? = null, val extraction: JsonObject? = null,
)

@Serializable data class ConflictPair(val kind: String, val a: EventBrief, val b: EventBrief)
@Serializable data class Today(
    val date: String, val today: List<EventBrief> = emptyList(), val due_soon: List<EventBrief> = emptyList(),
    val upcoming: List<EventBrief> = emptyList(), val new_notices: List<NoticeBrief> = emptyList(),
    val conflicts: List<ConflictPair> = emptyList(), val review_count: Int = 0, val quiet: Boolean = true,
    val cards: List<CardItem> = emptyList(),
)

@Serializable data class ReviewReason(val key: String, val text: String)
@Serializable data class JobCand(val id: Int, val company: String, val position: String? = null, val stage: String? = null,
                                 val job_type: String = "未分类", val why: List<String> = emptyList(), val score: Int = 0)
@Serializable data class NewJob(val company: String, val position: String? = null)
@Serializable data class TimeAlt(val value: String? = null, val label: String)
@Serializable data class TimeItem(val field: String, val label: String, val text: String? = null, val guess: String? = null,
                                  val flags: List<String> = emptyList(), val basis: String = "",
                                  val alternatives: List<TimeAlt> = emptyList(), val required: Boolean = false)
@Serializable data class ReviewItem(
    val id: Int, val source: String, val folder: String? = null, val sender: String? = null, val subject: String? = null,
    val received_at: String? = null, val company: String? = null, val position: String? = null,
    val stage: String? = null, val notice_type: String? = null, val job_id: Int? = null, val event_id: Int? = null,
    val reasons: List<ReviewReason> = emptyList(), val need_job: Boolean = false, val current_job: JobCand? = null,
    val suggested_job_id: Int? = null, val candidates: List<JobCand> = emptyList(), val others: List<JobCand> = emptyList(),
    val new_job: NewJob? = null, val times: List<TimeItem> = emptyList(), val evidence: Map<String, String> = emptyMap(),
)
/** 一键决定：job_id / new_job / company 三选一；times 为字段 → 时间，空串表示清除 */
@Serializable data class ReviewDecision(val ignore: Boolean = false, val job_id: Int? = null, val new_job: Boolean = false,
                                        val company: String? = null, val position: String? = null,
                                        val times: Map<String, String> = emptyMap())
@Serializable data class EventAction(val confirmed: Boolean? = null, val start_at: String? = null)

@Serializable data class ReminderItem(val id: Int, val event_id: Int? = null, val level: String, val kind: String = "",
                                      val title: String, val body: String, val due_at: String, val missed: Boolean = false,
                                      val muted: Boolean = false)
@Serializable data class Ack(val ids: List<Int>)
@Serializable data class LlmState(val ok: Boolean, val queued: Int = 0, val note: String = "", val name: String = "")
@Serializable data class PushState(val ok: Boolean, val note: String = "")
@Serializable data class AccessStatus(val mailboxes: List<Mailbox>, val llm: LlmState, val push: PushState,
                                      val email_reminder: Boolean, val server_time: String? = null)
@Serializable data class ApiError(val code: String = "ERROR", val message: String = "出错了")

interface YingyueApi {
    @POST("api/v1/auth/code") suspend fun sendCode(@Body c: CodeReq): CodeResp
    @POST("api/v1/auth/register") suspend fun register(@Body r: RegisterReq): AuthResp
    @POST("api/v1/auth/reset") suspend fun resetPassword(@Body r: RegisterReq): AuthResp
    @POST("api/v1/auth/password") suspend fun changePassword(@Body p: PwChange): Ok
    @POST("api/v1/auth/logout") suspend fun logout(): Ok
    @POST("api/v1/auth/login") suspend fun login(@Body c: Cred): AuthResp
    @GET("api/v1/me") suspend fun me(): Me
    @PATCH("api/v1/me") suspend fun updateMe(@Body p: Prefs): Me
    @DELETE("api/v1/me/data") suspend fun deleteAll(): Ok
    @GET("api/v1/consent") suspend fun consent(): Consent
    @POST("api/v1/mailboxes") suspend fun bind(@Body b: BindReq): Mailbox
    @GET("api/v1/mailboxes") suspend fun mailboxes(): List<Mailbox>
    @DELETE("api/v1/mailboxes/{id}") suspend fun unbind(@Path("id") id: Int, @Query("purge") purge: Boolean): Ok
    @POST("api/v1/sync") suspend fun syncNow(): Ok
    @POST("api/v1/notices/import") suspend fun importText(@Body s: ShareReq): Created
    @GET("api/v1/notices/{id}") suspend fun notice(@Path("id") id: Int): NoticeFull
    @GET("api/v1/today") suspend fun today(): Today
    @GET("api/v1/jobs") suspend fun jobs(): List<Job>
    @GET("api/v1/jobs/{id}") suspend fun job(@Path("id") id: Int): Job
    @PATCH("api/v1/jobs/{id}") suspend fun patchJob(@Path("id") id: Int, @Body p: JobPatch): Job
    @GET("api/v1/events") suspend fun events(@Query("start") start: String, @Query("days") days: Int): List<EventBrief>
    @GET("api/v1/events/{id}") suspend fun event(@Path("id") id: Int): EventFull
    @PATCH("api/v1/events/{id}") suspend fun patchEvent(@Path("id") id: Int, @Body a: EventAction): EventFull
    @GET("api/v1/review") suspend fun review(): List<ReviewItem>
    @POST("api/v1/review/{id}") suspend fun decide(@Path("id") id: Int, @Body d: ReviewDecision): Ok
    @GET("api/v1/reminders") suspend fun dueReminders(): List<ReminderItem>
    @POST("api/v1/reminders/ack") suspend fun ack(@Body a: Ack): Ok
    @GET("api/v1/reminders/upcoming") suspend fun upcomingReminders(): List<ReminderItem>
    @GET("api/v1/status") suspend fun status(): AccessStatus
    @GET("api/v1/stats") suspend fun stats(): Stats
    @GET("api/v1/cards") suspend fun cards(@Query("state") state: String = "pending"): List<CardItem>
    @GET("api/v1/cards/{id}") suspend fun card(@Path("id") id: Int): CardItem
    @POST("api/v1/cards/{id}/answer") suspend fun answer(@Path("id") id: Int, @Body a: CardAnswer): CardItem
    @POST("api/v1/cards/{id}/approve") suspend fun approve(@Path("id") id: Int, @Body a: Approve): ApproveResp
    @POST("api/v1/cards/{id}/reject") suspend fun reject(@Path("id") id: Int): CardItem
    @POST("api/v1/events/{id}/confirm-reply") suspend fun confirmReply(@Path("id") id: Int, @Body r: ConfirmReplyReq): CardItem
    @POST("api/v1/events/{id}/help") suspend fun help(@Path("id") id: Int, @Body h: HelpReq): RunState
    @GET("api/v1/runs/{id}") suspend fun run(@Path("id") id: Int): RunState
    @POST("api/v1/notices/import-image") suspend fun importImage(@Body i: ImageReq): ImageResp
    @POST("api/v1/events/{id}/page") suspend fun readPage(@Path("id") id: Int, @Body p: PageReq): PageResp
}

val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = false }

object Net {
    @Volatile private var cached: Pair<String, YingyueApi>? = null

    fun api(store: Store): YingyueApi {
        val base = store.server.trimEnd('/') + "/"
        cached?.let { if (it.first == base) return it.second }
        val auth = Interceptor { chain ->
            val b = chain.request().newBuilder()
                .header("X-Trace-Id", UUID.randomUUID().toString().replace("-", "").take(12))
            store.token?.let { b.header("Authorization", "Bearer $it") }
            chain.proceed(b.build())
        }
        val client = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(60, TimeUnit.SECONDS)
            .addInterceptor(auth)
            .build()
        val api = Retrofit.Builder().baseUrl(base).client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build().create(YingyueApi::class.java)
        cached = base to api
        return api
    }
}

/** 把异常转成给学生看的一句话。 */
fun Throwable.friendly(): String = when (this) {
    is HttpException -> runCatching {
        json.decodeFromString(ApiError.serializer(), response()?.errorBody()?.string() ?: "").message
    }.getOrElse { "服务返回错误（${code()}）" }
    is java.net.UnknownHostException, is java.net.ConnectException -> "连不上服务器，请检查网络"
    is java.net.SocketTimeoutException -> "服务器响应超时，请稍后再试"
    // 服务没开、端口不通时握手阶段就被断开，也表现为 SSLException，按"连不上"提示
    is javax.net.ssl.SSLException ->
        if (message.orEmpty().contains(Regex("reset|closed|EOF|Connection", RegexOption.IGNORE_CASE)))
            "连不上服务器，请稍后再试"
        else "安全连接失败（证书不受信任或已过期）：${message ?: ""}"
    is java.io.IOException -> "连不上服务器，请检查网络"
    else -> message ?: toString()
}
