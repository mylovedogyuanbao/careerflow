"""代发邮件：只执行学生已同意的确认卡片（02 §2.3.5 安全与确认）。

- 执行前再次校验：卡片属于该学生、状态为已同意、收件人仍在允许范围内；
- 幂等：同一卡片只发一次（sent_mails.card_id 唯一）；
- 演示数据（虚构公司，域名带 -sim）不真实发出，只记录为"演示发送"。
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, logutil, security, tools
from .models import Card, Event, Mailbox, Notice, SentMail, User, now

log = logutil.get("mailer")


class SendError(Exception):
    pass


def _is_demo(db: Session, ev: Event | None, to: str) -> bool:
    if "-sim" in to.split("@")[-1]:
        return True
    if ev is None:
        return False
    return db.scalars(select(Notice.id).where(Notice.job_id == ev.job_id, Notice.demo.is_(True))).first() is not None


def sending_mailbox(db: Session, user: User, in_reply_to: str | None, ev: Event | None) -> Mailbox | None:
    """绑定了多个邮箱时，从收到这封通知的邮箱回复；找不到时用登录邮箱，再退回第一个。"""
    mine = {m.id: m for m in db.scalars(select(Mailbox).where(Mailbox.user_id == user.id))}
    if not mine:
        return None
    if in_reply_to:
        n = db.scalars(select(Notice).where(Notice.user_id == user.id, Notice.message_id == in_reply_to)).first()
        if n is not None and n.mailbox_id in mine:
            return mine[n.mailbox_id]
    if ev is not None:
        n = db.scalars(select(Notice).where(Notice.user_id == user.id, Notice.job_id == ev.job_id,
                                            Notice.mailbox_id.is_not(None)).order_by(Notice.received_at.desc())).first()
        if n is not None and n.mailbox_id in mine:
            return mine[n.mailbox_id]
    login = next((m for m in mine.values() if user.email and m.address.lower() == user.email.lower()), None)
    return login or next(iter(mine.values()))


def send_card(db: Session, user: User, card: Card) -> SentMail:
    if card.user_id != user.id or card.kind != "send_email":
        raise SendError("卡片不存在")
    done = db.scalars(select(SentMail).where(SentMail.card_id == card.id)).first()
    if done is not None:
        return done
    if card.state != "approved":
        raise SendError("卡片尚未同意")
    p = card.payload
    ev = db.get(Event, card.event_id) if card.event_id else None
    if ev is not None and p["to"] not in tools.recipients(tools.Ctx(db, user), ev):
        raise SendError("收件人不在允许范围内")
    if tools.placeholder(p["body"]):
        raise SendError(f"正文里还有未填写的占位 {tools.placeholder(p['body'])}，请先修改")
    simulated = _is_demo(db, ev, p["to"]) or config.get("YY_SEND_MAIL", "1") != "1"
    mid = None
    if not simulated:
        mb = sending_mailbox(db, user, p.get("in_reply_to"), ev)
        if mb is None:
            raise SendError("没有绑定邮箱，无法代发")
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = mb.address, p["to"], p["subject"]
        m["Date"] = formatdate(localtime=True)
        mid = make_msgid(domain=mb.address.split("@")[1])
        m["Message-ID"] = mid
        if p.get("in_reply_to"):
            m["In-Reply-To"] = m["References"] = p["in_reply_to"]
        m.set_content(p["body"])
        try:
            with smtplib.SMTP_SSL(mb.smtp_host, mb.smtp_port, timeout=30) as s:
                s.login(mb.address, security.decrypt(mb.secret))
                s.send_message(m)
        except Exception as e:  # noqa: BLE001
            card.state, card.result = "failed", f"发送失败：{type(e).__name__}"
            db.commit()
            log.warning("send_failed", card=card.id, error=type(e).__name__)
            raise SendError("发送失败，请检查邮箱授权码或稍后重试") from e
    sm = SentMail(user_id=user.id, card_id=card.id, event_id=card.event_id, to=p["to"], subject=p["subject"],
                  message_id=mid, simulated=simulated)
    db.add(sm)
    card.state, card.resolved_at = "sent", now()
    card.result = "演示数据：未真实发出" if simulated else "已发送"
    if ev is not None:
        if p.get("purpose") == "confirm":
            ev.confirmed = True
        if p.get("purpose") == "reschedule":
            ev.reschedule_requested_at = now()
    db.commit()
    log.info("sent", card=card.id, simulated=simulated, to=p["to"])
    return sm
