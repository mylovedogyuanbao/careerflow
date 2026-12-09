"""运行告警与每日运维摘要（02 §2.4.4）。

告警：每 5 分钟检查一次，发现问题写 ERROR 级日志并记入 alerts 表；同一问题未恢复前只记一条，恢复后自动关闭。
- 邮箱登录持续被拒（授权码可能失效）15 分钟以上；连接中断 60 分钟以上；
- 大模型调用失败率突增：近 30 分钟至少 5 次调用、失败率达 30%；
- 提醒下发失败：已过点 5 分钟仍未触发（到点任务停摆）；近 1 小时应发的提醒邮件发送失败；
- 处理失败排队的通知达到 5 条。
每日 08:30 生成运维摘要：过去 24 小时的通知、大模型、提醒、邮箱、告警与备份情况。

告警和摘要都显示在管理端；.env 设置 ADMIN_ALERT_EMAIL 后，新告警和每日摘要同时经系统发件箱发到该地址。
内容只含统计与元数据，邮箱地址脱敏，不含任何通知内容。
"""

from __future__ import annotations

import datetime as dt
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import accounts, config, logutil, maintenance
from .models import (AgentRun, Alert, LlmCall, Mailbox, Notice, OpsDigest, Reminder, SessionLocal, User, now)

log = logutil.get("alerts")
TZ = ZoneInfo(config.TZ_NAME)

MAILBOX_AUTH_MIN = 15
MAILBOX_DOWN_MIN = 60
LLM_WINDOW_MIN, LLM_MIN_CALLS, LLM_FAIL_RATE = 30, 5, 0.3
REMINDER_STUCK_MIN = 5
FAILED_NOTICES = 5

KIND_LABEL = {
    "mailbox_auth": "邮箱登录被拒", "mailbox_down": "邮箱连接中断", "llm_fail": "大模型失败率高",
    "reminder_stuck": "提醒未触发", "reminder_email": "提醒邮件失败", "notice_failed": "通知处理失败",
}


def _findings(db: Session, cur: dt.datetime) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for m in db.scalars(select(Mailbox).where(Mailbox.state == "error")):
        mins = int((cur - (m.last_sync_at or m.created_at)).total_seconds() // 60)
        who = f"邮箱 #{m.id}（{logutil.mask_text(m.address)}）"
        if "授权码" in (m.last_error or ""):
            if mins >= MAILBOX_AUTH_MIN:
                out[("mailbox_auth", str(m.id))] = f"{who}登录持续被拒 {mins} 分钟，授权码可能已失效，需提醒学生重新绑定"
        elif mins >= MAILBOX_DOWN_MIN:
            out[("mailbox_down", str(m.id))] = f"{who}连接中断已 {mins} 分钟：{m.last_error or ''}"

    calls = db.scalars(select(LlmCall).where(LlmCall.at >= cur - dt.timedelta(minutes=LLM_WINDOW_MIN))).all()
    bad = sum(not c.ok for c in calls)
    if len(calls) >= LLM_MIN_CALLS and bad / len(calls) >= LLM_FAIL_RATE:
        errs = sorted({c.error for c in calls if not c.ok and c.error})[:3]
        out[("llm_fail", "")] = (f"近 {LLM_WINDOW_MIN} 分钟大模型调用 {len(calls)} 次，失败 {bad} 次"
                                 f"（{bad * 100 // len(calls)}%）" + (f"：{'、'.join(errs)}" if errs else ""))

    stuck = db.scalar(select(func.count(Reminder.id)).where(
        Reminder.state == "scheduled", Reminder.due_at < cur - dt.timedelta(minutes=REMINDER_STUCK_MIN)))
    if stuck:
        out[("reminder_stuck", "")] = f"{stuck} 条提醒已过点 {REMINDER_STUCK_MIN} 分钟仍未触发，到点任务可能停了"

    # dispatch 只在发信成功（或无可用邮箱）时把 emailed 置真；应发而未发即为发送失败
    # 过点超过 1 小时才触发的提醒按设计不再发邮件，不算失败
    missed = sum(1 for r in db.scalars(select(Reminder).join(User, User.id == Reminder.user_id).where(
        Reminder.fired_at >= cur - dt.timedelta(hours=1), Reminder.level.in_(("urgent", "event")),
        Reminder.emailed.is_(False), User.email_reminder.is_(True)))
        if (r.fired_at - r.due_at).total_seconds() < 3600)
    if missed:
        out[("reminder_email", "")] = f"近 1 小时有 {missed} 条提醒的邮件发送失败（详见日志 reminder_email_failed）"

    failed = db.scalar(select(func.count(Notice.id)).where(Notice.state == "failed"))
    if failed >= FAILED_NOTICES:
        out[("notice_failed", "")] = f"{failed} 条通知处理失败在排队，可在维护页一键重新处理"
    return out


def check(db: Session) -> list[Alert]:
    """检查一轮：新问题开告警，持续的更新时间，已恢复的关闭。返回本轮新开的告警。"""
    cur = now()
    found = _findings(db, cur)
    active = {(a.kind, a.key): a for a in db.scalars(select(Alert).where(Alert.resolved_at.is_(None)))}
    new: list[Alert] = []
    for k, msg in found.items():
        a = active.get(k)
        if a is not None:
            a.last_at, a.message = cur, msg
            continue
        a = Alert(kind=k[0], key=k[1], message=msg, first_at=cur, last_at=cur)
        db.add(a)
        new.append(a)
        log.error("alert", kind=k[0], key=k[1], message=msg)
    for k, a in active.items():
        if k not in found:
            a.resolved_at = cur
            log.info("alert_resolved", kind=a.kind, key=a.key)
    db.commit()
    if new:
        body = "\n".join(f"· [{KIND_LABEL.get(a.kind, a.kind)}] {a.message}" for a in new)
        _mail(f"【应约告警】{len(new)} 项新问题", f"{body}\n\n详情见管理端「告警」页。")
    return new


def check_job() -> None:
    with SessionLocal() as db:
        check(db)


# ---------- 每日运维摘要 ----------

def _pct(xs: list[float], p: float) -> str:
    if not xs:
        return "-"
    xs = sorted(xs)
    return f"{xs[min(len(xs) - 1, int(p * len(xs)))]:.1f}"


def _t(t: dt.datetime | None) -> str:
    return t.astimezone(TZ).strftime("%m-%d %H:%M") if t else "-"


def digest_text(db: Session, cur: dt.datetime | None = None) -> str:
    cur = cur or now()
    d1 = cur - dt.timedelta(hours=24)
    lines = [f"应约运维摘要 · {cur.astimezone(TZ).strftime('%Y-%m-%d %H:%M')}（过去 24 小时）",
             f"线上版本：{config.revision() or '未记录'}", ""]

    users = db.scalar(select(func.count(User.id)))
    new_users = db.scalar(select(func.count(User.id)).where(User.created_at >= d1))
    mbs = dict(db.execute(select(Mailbox.state, func.count()).group_by(Mailbox.state)).all())
    lines += [f"【账号与邮箱】账号 {users}（新增 {new_users}）；邮箱 {sum(mbs.values())} 个："
              f"正常 {mbs.get('ok', 0)}、异常 {mbs.get('error', 0)}、暂停 {mbs.get('paused', 0)}"]

    st = dict(db.execute(select(Notice.state, func.count()).where(Notice.created_at >= d1).group_by(Notice.state)).all())
    lines += [f"【通知】新到 {sum(st.values())}：相关 {st.get('done', 0) + st.get('review', 0)}（待核实 {st.get('review', 0)}）、"
              f"无关 {st.get('irrelevant', 0)}、失败 {st.get('failed', 0)}；失败排队共 "
              f"{db.scalar(select(func.count(Notice.id)).where(Notice.state == 'failed'))}"]

    calls = db.scalars(select(LlmCall).where(LlmCall.at >= d1)).all()
    ms = [c.ms / 1000 for c in calls if c.ok]
    lines += [f"【大模型】调用 {len(calls)}、失败 {sum(not c.ok for c in calls)}、重试 {sum(c.attempts - 1 for c in calls)}；"
              f"耗时 P50 {_pct(ms, .5)} 秒 / P90 {_pct(ms, .9)} 秒；token 输入 {sum(c.tokens_in or 0 for c in calls)}、"
              f"输出 {sum(c.tokens_out or 0 for c in calls)}"]

    rems = db.scalars(select(Reminder).where(Reminder.due_at >= d1, Reminder.due_at <= cur,
                                           Reminder.state != "cancelled")).all()
    fired = [r for r in rems if r.fired_at]
    lag = [(r.fired_at - r.due_at).total_seconds() for r in fired]
    lines += [f"【提醒】应到点 {len(rems)}、已触发 {len(fired)}（延迟 P90 {_pct(lag, .9)} 秒）、"
              f"已在手机显示 {sum(1 for r in rems if r.delivered_at)}、发邮件 {sum(r.emailed for r in rems)}、"
              f"模式静音 {sum(r.state == 'muted' for r in rems)}"]

    runs = dict(db.execute(select(AgentRun.state, func.count()).where(AgentRun.created_at >= d1)
                           .group_by(AgentRun.state)).all())
    lines += [f"【智能体】运行 {sum(runs.values())}：" + ("、".join(f"{k} {v}" for k, v in sorted(runs.items())) or "无")]

    opened = db.scalars(select(Alert).where(Alert.first_at >= d1).order_by(Alert.first_at)).all()
    active = db.scalars(select(Alert).where(Alert.resolved_at.is_(None)).order_by(Alert.first_at)).all()
    lines += ["", f"【告警】24 小时内新开 {len(opened)}，当前未恢复 {len(active)}"]
    lines += [f"  · 未恢复 [{KIND_LABEL.get(a.kind, a.kind)}] {a.message}（自 {_t(a.first_at)}）" for a in active]
    lines += [f"  · 已恢复 [{KIND_LABEL.get(a.kind, a.kind)}] {_t(a.first_at)} → {_t(a.resolved_at)}"
              for a in opened if a.resolved_at]

    bk = maintenance.list_backups()
    sz = maintenance.sizes()
    lines += ["", f"【维护】数据库 {sz['db_kb']} KB（预写日志 {sz['wal_kb']} KB）；最近备份 "
              + (bk[0].name if bk else "无") + f"，共 {len(bk)} 份"]
    return "\n".join(lines)


def daily_digest(db: Session) -> OpsDigest:
    text = digest_text(db)
    d = OpsDigest(at=now(), text=text)
    db.add(d)
    db.commit()
    log.info("daily_digest", id=d.id, active_alerts=db.scalar(
        select(func.count(Alert.id)).where(Alert.resolved_at.is_(None))))
    if _mail("【应约】每日运维摘要", text):
        d.emailed = True
        db.commit()
    return d


def digest_job() -> None:
    with SessionLocal() as db:
        daily_digest(db)


# ---------- 发给管理员 ----------

def _mail(subject: str, text: str) -> bool:
    """经系统发件箱发到 ADMIN_ALERT_EMAIL；未配置时只记日志。"""
    to, sender = config.get("ADMIN_ALERT_EMAIL"), accounts._sender()
    if not to or sender is None:
        return False
    addr, auth, host, port = sender
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = f"应约 <{addr}>", to, subject
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=addr.split("@")[1])
    m["X-Yingyue"] = "ops"
    m.set_content(text + "\n\n——应约云端服务（只含统计，不含通知内容）")
    try:
        with smtplib.SMTP_SSL(host, port, timeout=30) as s:
            s.login(addr, auth)
            s.send_message(m)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("ops_mail_failed", error=type(e).__name__)
        return False
