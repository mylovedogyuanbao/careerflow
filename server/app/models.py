"""数据对象（02 §2.1.4）：主链路的岗位、事项、通知、提醒，以及智能体的卡片、运行记录、轨迹、别名和发信记录。"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (JSON, TypeDecorator, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
                        create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from . import config


class Base(DeclarativeBase):
    pass


class UTC(TypeDecorator):
    """SQLite 不保存时区：一律换成 UTC 存，读出时补上 UTC。"""
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("时间必须带时区")
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=dt.timezone.utc) if value is not None else None


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)  # 新账号与 email 相同；早期账号为自起的用户名
    email: Mapped[str | None] = mapped_column(String(128), nullable=True)  # 登录邮箱（注册时经验证码验证）
    pw_hash: Mapped[str] = mapped_column(String(256))
    mode: Mapped[str] = mapped_column(String(16), default="both")  # campus / intern / both
    email_reminder: Mapped[bool] = mapped_column(Boolean, default=True)  # 紧急、事项提醒同时发到自己邮箱
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)  # 测试 / 演示账号：管理端可投放模拟通知、可查看内容
    sign_name: Mapped[str | None] = mapped_column(String(32), nullable=True)  # 代拟邮件的署名
    brief_hour: Mapped[int] = mapped_column(Integer, default=8)  # 每日简报时间（点）；-1 关闭
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class EmailCode(Base):
    """注册、找回密码的邮箱验证码：只存摘要，10 分钟有效，最多试 5 次。"""
    __tablename__ = "email_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(128), index=True)
    purpose: Mapped[str] = mapped_column(String(16))  # register / reset
    digest: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[dt.datetime] = mapped_column(UTC())
    tries: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class Token(Base):
    __tablename__ = "tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    digest: Mapped[str] = mapped_column(String(64), unique=True)  # 只存摘要
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class Mailbox(Base):
    __tablename__ = "mailboxes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    address: Mapped[str] = mapped_column(String(128))
    imap_host: Mapped[str] = mapped_column(String(128))
    imap_port: Mapped[int] = mapped_column(Integer, default=993)
    smtp_host: Mapped[str] = mapped_column(String(128))
    smtp_port: Mapped[int] = mapped_column(Integer, default=465)
    secret: Mapped[str] = mapped_column(Text)  # AES-GCM 密文
    consent_at: Mapped[dt.datetime] = mapped_column(UTC())
    consent_version: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16), default="ok")  # ok / error / paused
    last_sync_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class FolderState(Base):
    __tablename__ = "folder_states"
    __table_args__ = (UniqueConstraint("mailbox_id", "folder"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mailbox_id: Mapped[int] = mapped_column(ForeignKey("mailboxes.id", ondelete="CASCADE"))
    folder: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(16))  # inbox / junk
    uidvalidity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_uid: Mapped[int] = mapped_column(Integer, default=0)


class Job(Base):
    """岗位：「公司 + 岗位」，进度线上的一行。"""
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    company: Mapped[str] = mapped_column(String(128))
    position: Mapped[str | None] = mapped_column(String(128), nullable=True)
    norm_key: Mapped[str] = mapped_column(String(256), index=True)
    job_type: Mapped[str] = mapped_column(String(8), default="未分类")
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)  # 当前环节
    result: Mapped[str | None] = mapped_column(String(16), nullable=True)  # Offer / 未通过
    touched: Mapped[bool] = mapped_column(Boolean, default=False)  # 学生操作过：不受求职模式影响
    updated_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    events: Mapped[list["Event"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class Notice(Base):
    """一条通知：邮件或分享导入的文本。"""
    __tablename__ = "notices"
    __table_args__ = (UniqueConstraint("user_id", "message_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mailbox_id: Mapped[int | None] = mapped_column(ForeignKey("mailboxes.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String(16))  # email / share
    demo: Mapped[bool] = mapped_column(Boolean, default=False)  # 演示数据（管理端注入，或带 X-Yingyue-Demo 信头）
    folder: Mapped[str | None] = mapped_column(String(16), nullable=True)  # inbox / junk
    message_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(256), nullable=True)
    references: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender: Mapped[str | None] = mapped_column(String(256), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(512), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)  # 判为无关后清空
    received_at: Mapped[dt.datetime] = mapped_column(UTC())
    state: Mapped[str] = mapped_column(String(16), default="new")  # new / irrelevant / done / review / failed / ignored
    relevance_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    relevance_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    extraction: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    resolved: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    review_hint: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 大模型归并拿不准时的倾向与依据
    review_reasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    trace_id: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class Event(Base):
    """事项：一次需要参加或完成的安排。"""
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    stage: Mapped[str] = mapped_column(String(16))
    start_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    latest_entry_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    end_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    confirm_method: Mapped[str | None] = mapped_column(String(16), nullable=True)
    confirm_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirm_deadline: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    reschedule_rule: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)
    prep_items: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)  # 字段 → 原文片段
    flags: Mapped[dict] = mapped_column(JSON, default=dict)  # 字段 → 程序标记（推算得出 等）
    confidence: Mapped[str] = mapped_column(String(4), default="中")
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    round: Mapped[str | None] = mapped_column(String(16), nullable=True)  # 轮次：一面、二面、HR面……（大模型从原文抽取）
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    previous_start: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    awaiting_new: Mapped[bool] = mapped_column(Boolean, default=False)  # 原时间作废、等待新安排
    reschedule_requested_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    followup_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)  # 改期跟进到点
    source_notice_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    job: Mapped[Job] = relationship(back_populates="events")


class Change(Base):
    """变更记录：每次修改的旧值、新值和依据。"""
    __tablename__ = "changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String(32))
    old: Mapped[str | None] = mapped_column(String(256), nullable=True)
    new: Mapped[str | None] = mapped_column(String(256), nullable=True)
    by: Mapped[str] = mapped_column(String(16))  # notice / student
    notice_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class Reminder(Base):
    """提醒：云端排期，到点后由 App 拉取显示（Beta 0.1 暂未接推送），可选同时发到学生邮箱。"""
    __tablename__ = "reminders"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(24))  # confirm_24h / confirm_2h / eve / before_1h / before_15m / new / conflict / changed
    level: Mapped[str] = mapped_column(String(8))  # urgent / event / normal
    due_at: Mapped[dt.datetime] = mapped_column(UTC(), index=True)
    title: Mapped[str] = mapped_column(String(128))
    body: Mapped[str] = mapped_column(String(512))
    state: Mapped[str] = mapped_column(String(12), default="scheduled")  # scheduled / due / delivered / cancelled / muted
    fired_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    delivered_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    emailed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class LlmCall(Base):
    """大模型调用记录：只记用途、耗时、token 与成败，不记输入输出内容（用于性能与流量分析）。"""
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(UTC(), default=now, index=True)
    purpose: Mapped[str] = mapped_column(String(16))
    ok: Mapped[bool] = mapped_column(Boolean)
    ms: Mapped[int] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(16), nullable=True)


class Alert(Base):
    """运行告警（02 §2.4.4）：同一问题（kind + key）未恢复前只记一条，持续期间更新 last_at，恢复后写 resolved_at。
    只记统计与元数据（邮箱地址脱敏），不含通知内容。"""
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))
    key: Mapped[str] = mapped_column(String(32), default="")
    message: Mapped[str] = mapped_column(String(256))
    first_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now, index=True)
    last_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)


class OpsDigest(Base):
    """每日运维摘要：过去 24 小时的运行统计与告警汇总（纯文本，不含通知内容）。"""
    __tablename__ = "ops_digests"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(UTC(), default=now, index=True)
    text: Mapped[str] = mapped_column(Text)
    emailed: Mapped[bool] = mapped_column(Boolean, default=False)


engine = create_engine(config.DB_URL, connect_args={"check_same_thread": False, "timeout": 30})


@event.listens_for(engine, "connect")
def _sqlite_pragmas(conn, _rec):
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Alias(Base):
    """岗位别名：大模型判为同一岗位或学生在待核实中并入时沉淀，之后直接命中（02 §2.3.3）。"""
    __tablename__ = "aliases"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(160))  # 规范化后的「公司|岗位」
    by: Mapped[str] = mapped_column(String(8))  # llm / student
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    __table_args__ = (UniqueConstraint("user_id", "key"),)


class AgentRun(Base):
    """智能体的一次运行：消息历史即检查点，等待学生时释放资源、回应后从这里继续（02 §2.3.5）。"""
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(16))  # conflict / reschedule / cancel / followup / deadline / help
    idem: Mapped[str] = mapped_column(String(64))  # 唤起的幂等键：同一原因不重复唤起
    event_ids: Mapped[list] = mapped_column(JSON, default=list)
    state: Mapped[str] = mapped_column(String(12), default="queued")  # queued / running / waiting / done / stopped / failed
    messages: Mapped[list] = mapped_column(JSON, default=list)
    rounds: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    wait_card_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wait_until: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(16), default="-")
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    __table_args__ = (UniqueConstraint("user_id", "idem"),)


class AgentStep(Base):
    """轨迹：每轮模型输出与每次工具调用，可在管理端逐步回放。"""
    __tablename__ = "agent_steps"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8))  # model / tool / student / system
    name: Mapped[str | None] = mapped_column(String(40), nullable=True)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    ms: Mapped[int] = mapped_column(Integer, default=0)
    blocked: Mapped[str | None] = mapped_column(String(128), nullable=True)  # 被安全层拦截的原因
    at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


class Card(Base):
    """交给学生的卡片：冲突方案卡（options）、提问（ask）、确认卡片（send_email）。"""
    __tablename__ = "cards"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(12))  # options / ask / send_email
    title: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    state: Mapped[str] = mapped_column(String(12), default="pending")  # pending / answered / approved / rejected / expired / sent / failed
    answer: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    deadline: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)
    result: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(UTC(), nullable=True)


class SentMail(Base):
    """经学生同意代发的邮件（幂等：同一卡片只发一次）。"""
    __tablename__ = "sent_mails"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    card_id: Mapped[int] = mapped_column(Integer, unique=True)
    event_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to: Mapped[str] = mapped_column(String(128))
    subject: Mapped[str] = mapped_column(String(256))
    message_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)  # 演示数据：不真实发出
    at: Mapped[dt.datetime] = mapped_column(UTC(), default=now)


# 已有数据库补列（SQLite 的 create_all 不会给旧表加列）
_ADD_COLUMNS = {
    "users": {"email": "VARCHAR(128)", "is_test": "BOOLEAN NOT NULL DEFAULT 0", "sign_name": "VARCHAR(32)", "brief_hour": "INTEGER NOT NULL DEFAULT 8"},
    "notices": {"demo": "BOOLEAN NOT NULL DEFAULT 0", "review_hint": "JSON"},
    "events": {"awaiting_new": "BOOLEAN NOT NULL DEFAULT 0", "reschedule_requested_at": "DATETIME",
               "followup_at": "DATETIME", "round": "VARCHAR(16)"},
}


def init_db() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for table, cols in _ADD_COLUMNS.items():
            have = {r[1] for r in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            for col, ddl in cols.items():
                if col not in have:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email ON users(email)")
