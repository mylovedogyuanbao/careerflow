"""分级提醒（02 §2.3.7）：云端排期、到点触发。

Beta 0.1 暂未接入 OPPO 推送：到点后标为"待送达"，由 App 打开、下拉刷新和后台定期拉取时显示为通知；
学生开启"提醒同时发到邮箱"时，紧急和事项提醒再发一封邮件到学生自己的邮箱（02 §2.3.10 的降级路径）。
"""

from __future__ import annotations

import datetime as dt
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import logutil, security
from .models import Event, Job, Mailbox, Notice, Reminder, User, now

log = logutil.get("remind")
TZ = ZoneInfo("Asia/Shanghai")
TIMED_KINDS = ("confirm_24h", "confirm_2h", "confirm_now", "eve", "before_1h", "before_15m")
REMINDER_SUBJECT = "【应约提醒】"
MODE_TYPES = {"campus": {"校招", "未分类"}, "intern": {"实习", "未分类"}, "both": {"校招", "实习", "未分类"}}


def _hm(t: dt.datetime) -> str:
    lt = t.astimezone(TZ)
    return f"{lt.month}月{lt.day}日 {lt:%H:%M}"


def _label(job: Job, ev: Event | None = None) -> str:
    stage = ev.stage if ev else (job.stage or "")
    return f"{job.company}{('·' + job.position) if job.position else ''} {stage}".strip()


def in_mode(user: User, job: Job) -> bool:
    return job.touched or job.job_type in MODE_TYPES.get(user.mode, MODE_TYPES["both"])


def _add(db: Session, user: User, job: Job | None, ev: Event | None, kind: str, level: str, due: dt.datetime,
         title: str, body: str, always: bool = False) -> None:
    state = "scheduled" if (always or job is None or in_mode(user, job)) else "muted"
    db.add(Reminder(user_id=user.id, event_id=ev.id if ev else None, kind=kind, level=level, due_at=due,
                    title=title[:128], body=body[:512], state=state))


def schedule_event(db: Session, user: User, ev: Event) -> None:
    """事项新建或时间变化后重排：先撤掉尚未触发的定时提醒，再按当前时间重新排。"""
    for r in db.scalars(select(Reminder).where(Reminder.event_id == ev.id, Reminder.state.in_(("scheduled", "muted")),
                                               Reminder.kind.in_(TIMED_KINDS))):
        r.state = "cancelled"
    if ev.cancelled:
        return
    job = ev.job
    cur = now()
    name = _label(job, ev)
    # 确认截止：24 小时以上的提前 24 小时；不足 24 小时的立即提醒；截止前 2 小时再提醒一次
    if ev.confirm_method in ("点链接", "回复邮件") and not ev.confirmed and ev.confirm_deadline and ev.confirm_deadline > cur:
        how = "点开确认链接" if ev.confirm_method == "点链接" else "回复邮件确认"
        left = ev.confirm_deadline - cur
        if left > dt.timedelta(hours=24):
            _add(db, user, job, ev, "confirm_24h", "urgent", ev.confirm_deadline - dt.timedelta(hours=24),
                 f"24 小时内截止：{name}", f"请在 {_hm(ev.confirm_deadline)} 前{how}")
        else:
            _add(db, user, job, ev, "confirm_now", "urgent", cur,
                 f"{int(left.total_seconds() // 3600)} 小时内截止：{name}", f"请在 {_hm(ev.confirm_deadline)} 前{how}")
        if left > dt.timedelta(hours=3):
            _add(db, user, job, ev, "confirm_2h", "urgent", ev.confirm_deadline - dt.timedelta(hours=2),
                 f"2 小时后截止：{name}", f"还没有标记已确认，请在 {_hm(ev.confirm_deadline)} 前{how}")
    # 事项：前一晚 20:00、开始前 1 小时、开始前 15 分钟
    if ev.start_at and ev.start_at > cur:
        only_date = "只有日期" in (ev.flags or {}).get("start_at", [])
        where = f"，{ev.location}" if ev.location else ""
        eve = (ev.start_at.astimezone(TZ) - dt.timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)
        if eve > cur and ev.start_at - eve > dt.timedelta(hours=3):
            _add(db, user, job, ev, "eve", "event", eve, f"明天 {name}",
                 f"{'明天' if only_date else _hm(ev.start_at)}{where}" + (f"；最晚入场 {_hm(ev.latest_entry_at)}" if ev.latest_entry_at else ""))
        if not only_date:
            for kind, delta, word in (("before_1h", 60, "1 小时后"), ("before_15m", 15, "15 分钟后")):
                due = ev.start_at - dt.timedelta(minutes=delta)
                if due > cur:
                    _add(db, user, job, ev, kind, "event", due, f"{word}开始：{name}", f"{_hm(ev.start_at)}{where}")


def new_notice(db: Session, user: User, notice: Notice, job: Job | None, ev: Event | None) -> None:
    if job is None:
        _add(db, user, None, None, "review", "normal", now(), "有一条通知需要核实", notice.subject or "请打开应约查看")
        return
    ext = notice.extraction or {}
    ntype = ext.get("notice_type") or "通知"
    title = f"{'已改期' if ntype == '改期' else '已取消' if ntype == '取消' else '新通知'}：{_label(job, ev)}"
    if ev and ev.start_at and not ev.cancelled:
        body = f"时间 {_hm(ev.start_at)}" + (f"（原定 {_hm(ev.previous_start)}）" if ev.previous_start and ntype == "改期" else "")
    elif ev and ev.cancelled:
        body = "该安排已取消" + ("，可能会另行通知新时间" if ev.previous_start else "")
    else:
        body = notice.subject or ""
    if notice.state == "review":
        body += "；有信息需要核实"
    level = "urgent" if ntype in ("改期", "取消") else "normal"
    _add(db, user, job, ev, "new", level, now(), title, body)


def conflict(db: Session, user: User, a: Event, b: Event, kind: str) -> None:
    key = f"conflict:{min(a.id, b.id)}-{max(a.id, b.id)}"
    if db.scalars(select(Reminder).where(Reminder.user_id == user.id, Reminder.kind == key)).first():
        return
    word = "时间冲突" if kind == "clash" else "时间紧张（相隔不到 30 分钟）"
    _add(db, user, a.job, a, key, "urgent", now(), f"{word}：{_label(a.job, a)}",
         f"与 {_label(b.job, b)} {('重叠' if kind == 'clash' else '相隔太近')}，请查看两边的改期规则", always=True)


# ---------- 到点触发 ----------

def dispatch(db: Session) -> int:
    cur = now()
    due = db.scalars(select(Reminder).where(Reminder.state == "scheduled", Reminder.due_at <= cur)).all()
    for r in due:
        r.state, r.fired_at = "due", cur
        user = db.get(User, r.user_id)
        late = (cur - r.due_at).total_seconds()
        log.info("reminder_fired", reminder=r.id, kind=r.kind, late_s=int(late))
        if user.email_reminder and r.level in ("urgent", "event") and late < 3600:
            try:
                _email(db, user, r)
                r.emailed = True
            except Exception as e:  # noqa: BLE001
                log.warning("reminder_email_failed", reminder=r.id, error=type(e).__name__)
    db.commit()
    return len(due)


def _email(db: Session, user: User, r: Reminder) -> None:
    mbs = db.scalars(select(Mailbox).where(Mailbox.user_id == user.id, Mailbox.state != "paused")).all()
    mb = next((m for m in mbs if user.email and m.address.lower() == user.email.lower()), mbs[0] if mbs else None)
    if mb is None:  # 提醒邮件优先发到登录邮箱
        return
    msg = EmailMessage()
    msg["From"] = mb.address
    msg["To"] = mb.address
    msg["Subject"] = f"{REMINDER_SUBJECT}{r.title}"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=mb.address.split("@")[1])
    msg["X-Yingyue"] = "reminder"
    msg.set_content(f"{r.title}\n{r.body}\n\n——应约（在 App 设置中可关闭邮件提醒）")
    with smtplib.SMTP_SSL(mb.smtp_host, mb.smtp_port, timeout=30) as s:
        s.login(mb.address, security.decrypt(mb.secret))
        s.send_message(msg)


# ---------- 沉默提醒与每日简报（02 §2.3.4、§2.3.7） ----------

SILENCE_DAYS = {"网申": 14, "笔试": 10, "测评": 10, "面试": 7}


def silence_check(db: Session) -> int:
    """处于网申 / 笔试 / 测评 / 面试环节、超过阈值没有任何新通知、也没有待办安排的岗位：提醒去官网查看状态。"""
    from .models import Notice as N
    cur, n = now(), 0
    for job in db.scalars(select(Job).where(Job.result.is_(None), Job.stage.in_(tuple(SILENCE_DAYS)))):
        last = db.scalars(select(N.received_at).where(N.job_id == job.id).order_by(N.received_at.desc())).first()
        if last is None or cur - last < dt.timedelta(days=SILENCE_DAYS[job.stage]):
            continue
        if any((e.start_at and e.start_at > cur) or (e.confirm_deadline and e.confirm_deadline > cur) or e.awaiting_new
               for e in job.events if not e.cancelled):
            continue
        key = f"silence:{job.id}:{job.stage}"
        if db.scalars(select(Reminder.id).where(Reminder.user_id == job.user_id, Reminder.kind == key)).first():
            continue
        days = (cur - last).days
        _add(db, db.get(User, job.user_id), job, None, key, "normal", cur, f"{days} 天没有消息：{_label(job)}",
             "建议到招聘官网查看投递状态，并检查垃圾邮件和短信拦截")
        n += 1
    db.commit()
    return n


def brief_text(db: Session, user: User) -> tuple[str, str]:
    """每日简报：今天的安排、即将截止、待决定的卡片、冲突、待核实。"""
    from . import pipeline
    from .models import Card
    from .models import Notice as N
    cur = now()
    day0 = dt.datetime.combine(cur.astimezone(TZ).date(), dt.time(), TZ)
    evs = [e for e in db.scalars(select(Event).where(Event.user_id == user.id, Event.cancelled.is_(False)))
           if in_mode(user, e.job)]
    todays = sorted([e for e in evs if e.start_at and day0 <= e.start_at < day0 + dt.timedelta(days=1)], key=lambda e: e.start_at)
    due = [e for e in evs if pipeline.status(e) == "待确认" and e.confirm_deadline and e.confirm_deadline < cur + dt.timedelta(hours=48)]
    cards = db.scalars(select(Card.id).where(Card.user_id == user.id, Card.state == "pending")).all()
    clash = [c for c in pipeline.find_conflicts(db, user.id) if c["kind"] == "clash"]
    review = db.scalars(select(N.id).where(N.user_id == user.id, N.state == "review")).all()
    new = db.scalars(select(N.id).where(N.user_id == user.id, N.state.in_(("done", "review")),
                                        N.created_at >= cur - dt.timedelta(hours=24))).all()
    parts = []
    if todays:
        parts.append("今天：" + "；".join(f"{e.start_at.astimezone(TZ):%H:%M} {_label(e.job, e)}" for e in todays))
    if due:
        parts.append(f"48 小时内要确认 {len(due)} 项")
    if cards:
        parts.append(f"{len(cards)} 件事等你决定")
    if clash:
        parts.append(f"{len(clash)} 处时间冲突")
    if review:
        parts.append(f"{len(review)} 条通知待核实")
    if new:
        parts.append(f"过去 24 小时新到 {len(new)} 条通知")
    if not parts:
        return "今日简报", "今天没有新的招聘通知，也没有要参加的安排"
    return f"今日简报：{'今天有 ' + str(len(todays)) + ' 场安排' if todays else '今天没有要参加的安排'}", "；".join(parts)


def daily_briefs(db: Session) -> int:
    """每 10 分钟检查：到了学生设定的简报时间、今天还没发过的，排一条简报。"""
    cur = now().astimezone(TZ)
    n = 0
    for user in db.scalars(select(User).where(User.brief_hour == cur.hour)):
        key = f"brief:{cur:%Y%m%d}"
        if db.scalars(select(Reminder.id).where(Reminder.user_id == user.id, Reminder.kind == key)).first():
            continue
        title, body = brief_text(db, user)
        db.add(Reminder(user_id=user.id, kind=key, level="brief", due_at=now(), title=title, body=body[:512]))
        n += 1
    db.commit()
    return n

