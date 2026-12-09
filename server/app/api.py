"""对 App 的接口（/api/v1）。时间一律带时区的 ISO 8601；错误返回稳定的错误码（02 §2.4.5）。"""

from __future__ import annotations

import datetime as dt
import json
import threading
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, object_session

from . import accounts, config, harness, logutil, mailer, mailsync, pipeline, security, tools
from . import review as review_mod
from .models import AgentRun, Card, Change, Event, Job, Mailbox, Notice, Reminder, SessionLocal, Token, User, now

router = APIRouter(prefix="/api/v1")
log = logutil.get("api")
TZ = ZoneInfo("Asia/Shanghai")

CONSENT_TEXT = """绑定邮箱前，请阅读并单独同意以下说明：

1. 应约会用你提供的授权码，在云端只读同步该邮箱的收件箱和垃圾邮件文件夹，不移动、不删除邮件，也不改变已读状态。
2. 判断为与求职无关的邮件，只看一眼就丢弃，不保存正文。
3. 规则无法判断的邮件，以及判断为招聘相关的邮件正文，会发送给深度求索公司的 DeepSeek 大模型服务（deepseek-flash）做判断和信息抽取。按 DeepSeek 开放平台隐私政策，这些内容在加密和去标识化处理后，可能被用于训练和改进模型，并会按其政策保存。
4. 授权码在云端加密保存，只在收信、发送提醒邮件，以及你在确认卡片上点「同意」后代发邮件时使用；你解绑邮箱时立即删除。
5. 你可以随时在「设置」中解绑邮箱、撤回本同意，并删除已上传的全部内容。
6. 不同意也可以使用应约：你仍可以把短信、邮件文字分享给应约来整理。"""


def db_dep():
    with SessionLocal() as db:
        yield db


def user_dep(authorization: str = Header(default=""), db: Session = Depends(db_dep)) -> User:
    tok = authorization.removeprefix("Bearer ").strip()
    if not tok:
        raise HTTPException(401, {"code": "AUTH_REQUIRED", "message": "请先登录"})
    t = db.scalars(select(Token).where(Token.digest == security.token_digest(tok))).first()
    if t is None or t.created_at < now() - TOKEN_TTL:
        raise HTTPException(401, {"code": "AUTH_INVALID", "message": "登录已失效，请重新登录"})
    return db.get(User, t.user_id)


def iso(t: dt.datetime | None) -> str | None:
    return t.astimezone(TZ).isoformat(timespec="minutes") if t else None


# ---------- 账号 ----------
# 账号用登录邮箱注册（验证码验证）；早期以用户名注册的账号仍可用用户名登录。

TOKEN_TTL = dt.timedelta(days=90)


class CodeReq(BaseModel):
    email: str = Field(max_length=128)
    purpose: str = Field(pattern="^(register|reset)$")


class Register(BaseModel):
    email: str = Field(max_length=128)
    code: str = Field(min_length=4, max_length=8)
    password: str = Field(min_length=6, max_length=64)


class Cred(BaseModel):
    account: str = Field(min_length=2, max_length=128, validation_alias=AliasChoices("account", "email", "username"))
    password: str = Field(min_length=1, max_length=64)


class PwChange(BaseModel):
    old_password: str = Field(min_length=1, max_length=64)
    new_password: str = Field(min_length=6, max_length=64)


def _acc_err(e: accounts.AccountError):
    return HTTPException(e.status, {"code": e.code, "message": e.message})


def _issue(db: Session, u: User) -> dict:
    tok, dig = security.new_token()
    db.add(Token(user_id=u.id, digest=dig))
    db.commit()
    return {"token": tok, "user": _me(u)}


def _by_email(db: Session, email: str) -> User | None:
    return db.scalars(select(User).where((User.email == email) | (User.username == email))).first()


@router.post("/auth/code")
def auth_code(r: CodeReq, db: Session = Depends(db_dep)):
    """发送注册或找回密码的验证码到邮箱。"""
    try:
        email = accounts.norm_email(r.email)
        exists = _by_email(db, email) is not None
        if r.purpose == "register" and exists:
            raise accounts.AccountError("USER_EXISTS", "这个邮箱已经注册，请直接登录或找回密码", 409)
        if r.purpose == "reset" and not exists:
            raise accounts.AccountError("NO_USER", "这个邮箱还没有注册", 404)
        dev = accounts.send_code(db, email, r.purpose)
    except accounts.AccountError as e:
        raise _acc_err(e) from e
    out = {"ok": True, "cooldown": int(accounts.COOLDOWN.total_seconds()), "message": f"验证码已发送到 {email}"}
    if dev is not None:
        out["dev_code"] = dev  # 仅开发调试模式
    return out


@router.post("/auth/register")
def register(r: Register, db: Session = Depends(db_dep)):
    try:
        email = accounts.norm_email(r.email)
        if _by_email(db, email) is not None:
            raise accounts.AccountError("USER_EXISTS", "这个邮箱已经注册，请直接登录", 409)
        accounts.check_code(db, email, "register", r.code)
    except accounts.AccountError as e:
        raise _acc_err(e) from e
    u = User(username=email, email=email, pw_hash=security.hash_password(r.password))
    db.add(u)
    db.flush()
    log.info("registered", user=u.id)
    return _issue(db, u)


@router.post("/auth/login")
def login(c: Cred, db: Session = Depends(db_dep)):
    acc = c.account.strip()
    key = acc.lower()
    try:
        accounts.check_locked(key)
    except accounts.AccountError as e:
        raise _acc_err(e) from e
    u = db.scalars(select(User).where((User.email == key) | (User.username == acc))).first()
    if u is None or not security.check_password(c.password, u.pw_hash):
        accounts.record_fail(key)
        raise HTTPException(401, {"code": "BAD_CREDENTIALS", "message": "邮箱或密码不对"})
    accounts.clear_fails(key)
    return _issue(db, u)


@router.post("/auth/reset")
def reset_password(r: Register, db: Session = Depends(db_dep)):
    """忘记密码：凭邮箱验证码设新密码；其他设备上的登录全部失效。"""
    try:
        email = accounts.norm_email(r.email)
        u = _by_email(db, email)
        if u is None:
            raise accounts.AccountError("NO_USER", "这个邮箱还没有注册", 404)
        accounts.check_code(db, email, "reset", r.code)
    except accounts.AccountError as e:
        raise _acc_err(e) from e
    u.pw_hash = security.hash_password(r.password)
    if not u.email:
        u.email = email
    db.execute(delete(Token).where(Token.user_id == u.id))
    accounts.clear_fails(email)
    log.info("password_reset", user=u.id)
    return _issue(db, u)


@router.post("/auth/password")
def change_password(p: PwChange, authorization: str = Header(default=""), u: User = Depends(user_dep),
                    db: Session = Depends(db_dep)):
    """修改密码：当前设备保持登录，其他设备上的登录失效。"""
    u = db.get(User, u.id)
    if not security.check_password(p.old_password, u.pw_hash):
        raise HTTPException(400, {"code": "BAD_PASSWORD", "message": "原密码不对"})
    u.pw_hash = security.hash_password(p.new_password)
    keep = security.token_digest(authorization.removeprefix("Bearer ").strip())
    db.execute(delete(Token).where(Token.user_id == u.id, Token.digest != keep))
    db.commit()
    return {"ok": True}


@router.post("/auth/logout")
def logout(authorization: str = Header(default=""), db: Session = Depends(db_dep)):
    """退出登录：作废当前令牌。"""
    tok = authorization.removeprefix("Bearer ").strip()
    if tok:
        db.execute(delete(Token).where(Token.digest == security.token_digest(tok)))
        db.commit()
    return {"ok": True}


def _me(u: User) -> dict:
    db = object_session(u)
    bound = []
    if db is not None:
        bound = [m.address.lower() for m in db.scalars(select(Mailbox).where(Mailbox.user_id == u.id))]
    return {"id": u.id, "username": u.username, "email": u.email, "mode": u.mode, "email_reminder": u.email_reminder,
            "sign_name": u.sign_name, "brief_hour": u.brief_hour,
            "login_mailbox_bound": bool(u.email) and u.email.lower() in bound, "mailbox_count": len(bound)}


@router.get("/me")
def me(u: User = Depends(user_dep)):
    return _me(u)


class Prefs(BaseModel):
    mode: str | None = Field(None, pattern="^(campus|intern|both)$")
    email_reminder: bool | None = None
    sign_name: str | None = Field(None, max_length=32)
    brief_hour: int | None = Field(None, ge=-1, le=23)


@router.patch("/me")
def update_me(p: Prefs, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    u = db.get(User, u.id)
    if p.mode is not None:
        u.mode = p.mode
    if p.email_reminder is not None:
        u.email_reminder = p.email_reminder
    if p.brief_hour is not None:
        u.brief_hour = p.brief_hour
    if p.sign_name is not None:
        u.sign_name = p.sign_name.strip() or None
    db.commit()
    return _me(u)


@router.delete("/me/data")
def delete_all(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """删除全部云端数据（含账号）。"""
    for mb in db.scalars(select(Mailbox).where(Mailbox.user_id == u.id)):
        mailsync.manager.stop(mb.id)
    db.execute(delete(User).where(User.id == u.id))
    db.commit()
    log.info("user_deleted", user=u.id)
    return {"ok": True}


# ---------- 邮箱绑定与同意 ----------

@router.get("/consent")
def consent():
    return {"version": config.CONSENT_VERSION, "text": CONSENT_TEXT}


class Bind(BaseModel):
    address: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    auth_code: str = Field(min_length=4, max_length=64)
    consent_version: str
    imap_host: str | None = None


@router.post("/mailboxes")
def bind(b: Bind, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    if b.consent_version != config.CONSENT_VERSION:
        raise HTTPException(400, {"code": "CONSENT_REQUIRED", "message": "请先阅读并同意最新的说明"})
    b.address = b.address.strip().lower()
    if db.scalars(select(Mailbox).where(Mailbox.user_id == u.id, Mailbox.address == b.address)).first():
        raise HTTPException(409, {"code": "MAILBOX_EXISTS", "message": "这个邮箱已经绑定"})
    try:
        ih, sh = mailsync.test_login(b.address, b.auth_code, b.imap_host)
    except Exception as e:  # noqa: BLE001
        log.warning("bind_failed", error=type(e).__name__)
        raise HTTPException(400, {"code": "MAIL_LOGIN_FAILED",
                                  "message": "登录失败：请确认已在邮箱设置中开启 IMAP/SMTP，并填写授权码（不是登录密码）"})
    mb = Mailbox(user_id=u.id, address=b.address, imap_host=ih, smtp_host=sh, secret=security.encrypt(b.auth_code),
                 consent_at=now(), consent_version=b.consent_version)
    db.add(mb)
    db.commit()
    mailsync.manager.ensure(mb.id)
    log.info("bound", mailbox=mb.id, address=b.address)
    return _mb(mb)


def _mb(m: Mailbox) -> dict:
    return {"id": m.id, "address": m.address, "state": m.state, "last_sync_at": iso(m.last_sync_at),
            "last_error": m.last_error, "consent_at": iso(m.consent_at)}


@router.get("/mailboxes")
def mailboxes(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    return [_mb(m) for m in db.scalars(select(Mailbox).where(Mailbox.user_id == u.id))]


@router.delete("/mailboxes/{mid}")
def unbind(mid: int, purge: bool = False, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """解绑即撤回同意：停止同步、删除授权码；purge=true 时一并删除来自该邮箱的通知原文。"""
    m = db.get(Mailbox, mid)
    if m is None or m.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "邮箱不存在"})
    mailsync.manager.stop(mid)
    if purge:
        db.execute(delete(Notice).where(Notice.mailbox_id == mid))
    db.delete(m)
    db.commit()
    return {"ok": True}


@router.post("/sync")
def sync_now(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """下拉刷新：让该学生的邮箱立即同步一轮。"""
    for m in db.scalars(select(Mailbox).where(Mailbox.user_id == u.id)):
        mailsync.manager.ensure(m.id)
        mailsync.manager.kick(m.id)
    return {"ok": True}


# ---------- 分享导入 ----------

class Share(BaseModel):
    text: str = Field(min_length=4, max_length=8000)
    received_at: dt.datetime | None = None  # 演示回放用：模拟收到时间


@router.post("/notices/import")
def import_text(s: Share, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    rec = s.received_at or now()
    if rec.tzinfo is None:
        rec = rec.replace(tzinfo=TZ)
    n = Notice(user_id=u.id, source="share", subject=s.text.strip().splitlines()[0][:80], body=s.text,
               received_at=rec, trace_id=logutil.new_trace())
    db.add(n)
    db.commit()
    nid = n.id
    threading.Thread(target=_process_bg, args=(nid,), daemon=True).start()
    return {"id": nid, "state": "new"}


class ImageShare(BaseModel):
    image: str = Field(min_length=100, max_length=6_000_000)  # data:image/...;base64,...


@router.post("/notices/import-image")
def import_image(s: ImageShare, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """截图分享：视觉模型抄出文字后与文字分享走同一流程；图片本身不保存（02 §2.3.6）。"""
    if not s.image.startswith("data:image/"):
        raise HTTPException(400, {"code": "BAD_IMAGE", "message": "只支持图片"})
    from . import llm
    try:
        text = llm.transcribe_image(s.image)
    except llm.LLMError as e:
        raise HTTPException(503, {"code": "LLM_DOWN", "message": "识别服务暂时不可用，请稍后再试或改为粘贴文字"}) from e
    if len(text.strip()) < 4:
        raise HTTPException(400, {"code": "NO_TEXT", "message": "图里没有识别到招聘相关文字"})
    n = Notice(user_id=u.id, source="share", folder="image", subject=text.strip().splitlines()[0][:80], body=text,
               received_at=now(), trace_id=logutil.new_trace())
    db.add(n)
    db.commit()
    nid = n.id
    threading.Thread(target=_process_bg, args=(nid,), daemon=True).start()
    return {"id": nid, "state": "new", "text": text}


def _process_bg(nid: int) -> None:
    with SessionLocal() as db:
        n = db.get(Notice, nid)
        if n is not None:
            pipeline.process(db, n)


# ---------- 浏览 ----------

def _job(j: Job, db: Session, u: User) -> dict:
    evs = [e for e in j.events if not e.cancelled]
    cur = now()
    upcoming = sorted([e for e in evs if (e.start_at or e.confirm_deadline or e.end_at or cur) >= cur],
                      key=lambda e: e.start_at or e.confirm_deadline or e.end_at or cur)
    nxt = upcoming[0] if upcoming else (max(evs, key=lambda e: e.updated_at) if evs else None)
    from .reminders import in_mode
    # 时间线的起点：最早一封归到这个岗位的通知（没有则用最早的事项）
    first = db.scalar(select(func.min(Notice.received_at)).where(Notice.job_id == j.id))
    if first is None and j.events:
        first = min(e.created_at for e in j.events)
    ends = [t for e in evs for t in (e.start_at, e.confirm_deadline, e.end_at) if t]
    # 实际经历过的阶段：有事项（未取消）或有归到该阶段的通知；进度线只点亮这些，不替学生补上没收到过通知的阶段
    stages = {e.stage for e in evs}
    stages |= {x.get("stage") for x in db.scalars(select(Notice.extraction).where(Notice.job_id == j.id, Notice.state == "done")) if x}
    stages |= {j.stage} | ({"Offer"} if j.result == "Offer" else set())
    stages.discard(None)
    return {"id": j.id, "stages": sorted(stages), "steps": _steps(j, db), "company": j.company, "position": j.position, "job_type": j.job_type, "stage": j.stage,
            "result": j.result, "in_mode": in_mode(u, j), "updated_at": iso(j.updated_at),
            "first_at": iso(first), "last_at": iso(max(ends)) if ends else None,
            "next": _event_brief(nxt) if nxt else None}


def _steps(j: Job, db: Session) -> list[dict]:
    """岗位的实际步骤，按收到通知的先后排（流程是一步一步往后长的；改期不改变它在流程里的位置）：
    每个事项一步（取消的也保留，显示划掉）；没有落成事项的通知（如只确认收到简历的网申）也算一步。不预设总步数。"""
    out = []
    for e in j.events:
        t = e.start_at or e.end_at or e.confirm_deadline
        out.append({"event_id": e.id, "stage": e.stage, "round": e.round, "label": e.round or e.stage,
                    "time": iso(t), "time_kind": "start" if e.start_at else ("due" if t else "none"),
                    "status": pipeline.status(e), "cancelled": e.cancelled, "previous_start": iso(e.previous_start),
                    "_k": e.created_at})
    seen = {e.source_notice_id for e in j.events}
    for n in db.scalars(select(Notice).where(Notice.job_id == j.id, Notice.event_id.is_(None), Notice.state == "done")):
        x = n.extraction or {}
        if n.id in seen or not x.get("stage") or x.get("notice_type") in ("结果", "改期", "取消"):
            continue
        out.append({"event_id": None, "stage": x["stage"], "round": x.get("round"), "label": x.get("round") or x["stage"],
                    "time": iso(n.received_at), "time_kind": "received", "status": "已收到", "cancelled": False,
                    "previous_start": None, "_k": n.received_at})
    out.sort(key=lambda d: d.pop("_k"))
    return out


def _event_brief(e: Event) -> dict:
    return {"id": e.id, "job_id": e.job_id, "company": e.job.company, "position": e.job.position, "stage": e.stage,
            "round": e.round, "job_type": e.job.job_type, "status": pipeline.status(e), "start_at": iso(e.start_at),
            "end_at": iso(e.end_at), "confirm_deadline": iso(e.confirm_deadline), "confirm_method": e.confirm_method,
            "confirmed": e.confirmed, "confirm_url": e.confirm_url, "location": e.location, "confidence": e.confidence,
            "flagged": bool(e.flags), "previous_start": iso(e.previous_start)}


def _event_full(e: Event, db: Session) -> dict:
    d = _event_brief(e)
    d.update({"latest_entry_at": iso(e.latest_entry_at), "confirm_url": e.confirm_url,
              "reschedule_rule": e.reschedule_rule, "contact": e.contact, "prep_items": e.prep_items or [],
              "evidence": e.evidence or {}, "flags": e.flags or {}, "cancelled": e.cancelled,
              "awaiting_new": e.awaiting_new, "followup_at": iso(e.followup_at),
              "reschedule_requested_at": iso(e.reschedule_requested_at)})
    d["notices"] = [_notice_brief(n) for n in db.scalars(select(Notice).where(
        (Notice.event_id == e.id) | (Notice.id == e.source_notice_id)).order_by(Notice.received_at))]
    d["changes"] = [{"field": c.field, "old": c.old, "new": c.new, "by": c.by, "at": iso(c.at)}
                    for c in db.scalars(select(Change).where(Change.event_id == e.id).order_by(Change.at))]
    conf = [c for c in pipeline.find_conflicts(db, e.user_id) if e.id in (c["a"], c["b"])]
    d["conflicts"] = [{"kind": c["kind"], "other": _event_brief(db.get(Event, c["b"] if c["a"] == e.id else c["a"]))}
                      for c in conf]
    d["cards"] = [_card(c, db) for c in db.scalars(select(Card).where(Card.event_id == e.id).order_by(Card.id.desc()))][:5]
    runs = db.scalars(select(AgentRun).where(AgentRun.user_id == e.user_id).order_by(AgentRun.id.desc()).limit(30)).all()
    d["agent"] = [{"id": r.id, "trigger": r.trigger, "state": r.state, "summary": r.summary if r.state == "done" else None,
                   "at": iso(r.updated_at)} for r in runs if e.id in (r.event_ids or []) and r.created_at >= e.created_at][:3]
    d["confirm_draft"] = _confirm_draft(db, e)
    return d


def _confirm_draft(db: Session, e: Event) -> dict | None:
    """去确认卡（02 §2.2.2）：需要回复邮件确认的事项，直接给出拟好的确认回复（模板拟写，不调用大模型）。"""
    if e.confirmed or e.cancelled or e.confirm_method != "回复邮件" or pipeline.status(e) != "待确认":
        return None
    u = db.get(User, e.user_id)
    d = tools.draft_reply(tools.Ctx(db, u), e.id, "confirm")
    if not d.get("to"):
        return None
    d["missing"] = tools.placeholder(d["body"])
    return d


class ConfirmReply(BaseModel):
    subject: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=4000)


@router.post("/events/{eid}/confirm-reply")
def confirm_reply(eid: int, r: ConfirmReply, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """把拟好的确认回复做成发信确认卡片；学生在卡片上点「同意」后才发出，发出后事项标为已确认。"""
    e = db.get(Event, eid)
    if e is None or e.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "事项不存在"})
    d = _confirm_draft(db, e)
    if d is None:
        raise HTTPException(409, {"code": "NO_DRAFT", "message": "这个事项不需要回复邮件确认，或找不到可回复的邮箱"})
    for old in db.scalars(select(Card).where(Card.event_id == e.id, Card.kind == "send_email", Card.state == "pending",
                                             Card.run_id.is_(None))):
        if (old.payload or {}).get("purpose") == "confirm":
            old.state, old.resolved_at, old.result = "rejected", now(), "已被新的确认回复替代"
    to = d["to"]
    c = Card(user_id=u.id, event_id=e.id, kind="send_email", title=f"发送确认参加：{e.job.company}{e.stage}",
             payload={"summary": f"将以你的邮箱发给 {to}，发送后无法撤回。", "to": to,
                      "subject": (r.subject or d["subject"])[:200], "body": (r.body or d["body"])[:4000],
                      "in_reply_to": d.get("in_reply_to"), "purpose": "confirm"},
             deadline=e.confirm_deadline if e.confirm_deadline and e.confirm_deadline > now() else None)
    db.add(c)
    db.commit()
    return _card(c, db)


def _notice_brief(n: Notice) -> dict:
    return {"id": n.id, "source": n.source, "folder": n.folder, "sender": n.sender, "subject": n.subject,
            "received_at": iso(n.received_at), "state": n.state, "relevance_by": n.relevance_by,
            "review_reasons": n.review_reasons or []}


def _visible_jobs(db: Session, u: User) -> list[Job]:
    return db.scalars(select(Job).where(Job.user_id == u.id).order_by(Job.updated_at.desc())).all()


@router.get("/jobs")
def jobs(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    return [_job(j, db, u) for j in _visible_jobs(db, u)]


@router.get("/jobs/{jid}")
def job_detail(jid: int, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    j = db.get(Job, jid)
    if j is None or j.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "岗位不存在"})
    d = _job(j, db, u)
    d["events"] = [_event_brief(e) for e in sorted(j.events, key=lambda e: e.start_at or e.created_at)]
    d["notices"] = [_notice_brief(n) for n in db.scalars(select(Notice).where(Notice.job_id == j.id)
                                                          .order_by(Notice.received_at.desc()))]
    return d


class JobPatch(BaseModel):
    job_type: str | None = Field(None, pattern="^(校招|实习|未分类)$")


@router.patch("/jobs/{jid}")
def job_patch(jid: int, p: JobPatch, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    j = db.get(Job, jid)
    if j is None or j.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "岗位不存在"})
    if p.job_type:
        j.job_type = p.job_type
    j.touched = True
    db.commit()
    return _job(j, db, u)


@router.get("/events")
def events(start: dt.date | None = None, days: int = Query(31, le=120), u: User = Depends(user_dep),
           db: Session = Depends(db_dep)):
    """App 内日历：某段时间内的事项（含已取消的，便于看到变化）。"""
    s = dt.datetime.combine(start or now().astimezone(TZ).date(), dt.time(), TZ)
    e = s + dt.timedelta(days=days)
    rows = db.scalars(select(Event).where(Event.user_id == u.id)).all()
    out = []
    for ev in rows:
        t = ev.start_at or ev.confirm_deadline or ev.end_at
        if t and s <= t < e:
            out.append(_event_brief(ev))
    return sorted(out, key=lambda x: x["start_at"] or x["confirm_deadline"] or x["end_at"])


@router.get("/events/{eid}")
def event_detail(eid: int, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    e = db.get(Event, eid)
    if e is None or e.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "事项不存在"})
    return _event_full(e, db)


class EventAction(BaseModel):
    confirmed: bool | None = None
    start_at: dt.datetime | None = None


@router.patch("/events/{eid}")
def event_patch(eid: int, a: EventAction, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """学生标记"已确认参加"，或手动修正开始时间。"""
    from . import reminders
    e = db.get(Event, eid)
    if e is None or e.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "事项不存在"})
    if a.confirmed is not None and a.confirmed != e.confirmed:
        db.add(Change(event_id=e.id, field="confirmed", old="否" if a.confirmed else "是",
                      new="是" if a.confirmed else "否", by="student"))
        e.confirmed = a.confirmed
    if a.start_at is not None:
        st = a.start_at if a.start_at.tzinfo else a.start_at.replace(tzinfo=TZ)
        db.add(Change(event_id=e.id, field="start_at", old=iso(e.start_at), new=iso(st), by="student"))
        e.start_at = st
        e.flags = {k: v for k, v in (e.flags or {}).items() if k != "start_at"}
    e.job.touched = True
    e.updated_at = now()
    db.flush()
    reminders.schedule_event(db, db.get(User, u.id), e)
    db.commit()
    return _event_full(e, db)


@router.get("/notices/{nid}")
def notice_detail(nid: int, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    n = db.get(Notice, nid)
    if n is None or n.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "通知不存在"})
    d = _notice_brief(n)
    d.update({"body": n.body, "relevance_reason": n.relevance_reason, "extraction": n.extraction,
              "resolved": n.resolved, "job_id": n.job_id, "event_id": n.event_id})
    return d


# ---------- 待核实 ----------

@router.get("/review")
def review(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """待核实列表：每条带拿不准的原因、候选岗位（含依据）、时间推算依据与备选（02 §2.2.2）。"""
    out = []
    for n in db.scalars(select(Notice).where(Notice.user_id == u.id, Notice.state == "review")
                        .order_by(Notice.received_at.desc())):
        d = _notice_brief(n)
        ext = n.extraction or {}
        d.update({"company": ext.get("company"), "position": ext.get("position"), "stage": ext.get("stage"),
                  "notice_type": ext.get("notice_type"), "job_id": n.job_id, "event_id": n.event_id})
        d.update(review_mod.options(db, u, n))
        out.append(d)
    return out


class ReviewDecision(BaseModel):
    ignore: bool = False
    job_id: int | None = None
    new_job: bool = False
    company: str | None = Field(None, max_length=64)
    position: str | None = Field(None, max_length=64)
    times: dict[str, str | None] = {}  # 字段 → ISO 时间；空串或 null 表示清除该字段
    start_at: dt.datetime | None = None  # 旧版 App：只改开始时间


@router.post("/review/{nid}")
def review_decide(nid: int, r: ReviewDecision, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    n = db.get(Notice, nid)
    if n is None or n.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "通知不存在"})
    if n.state != "review":
        raise HTTPException(409, {"code": "DONE", "message": "这条通知已经处理过了"})
    if r.job_id:
        j = db.get(Job, r.job_id)
        if j is None or j.user_id != u.id:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "岗位不存在"})
    try:
        times = {k: (dt.datetime.fromisoformat(v) if v else None) for k, v in r.times.items()}
    except ValueError as e:
        raise HTTPException(400, {"code": "BAD_TIME", "message": "时间格式不对"}) from e
    if r.start_at is not None:
        times["start_at"] = r.start_at
    bad = set(times) - {"start_at", "end_at", "confirm_deadline", "latest_entry_at"}
    if bad:
        raise HTTPException(400, {"code": "BAD_FIELD", "message": f"不能修改 {','.join(bad)}"})
    times = {k: (v.replace(tzinfo=TZ) if v is not None and v.tzinfo is None else v) for k, v in times.items()}
    try:
        pipeline.resolve_review(db, n, ignore=r.ignore, job_id=r.job_id, new_job=r.new_job, company=r.company,
                                position=r.position, times=times)
    except pipeline.ReviewError as e:
        db.rollback()
        raise HTTPException(400, {"code": "NEED_CHOICE", "message": str(e)}) from e
    return {"ok": True, "job_id": n.job_id, "event_id": n.event_id}


# ---------- 今日、提醒、接入状态 ----------

@router.get("/today")
def today(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """每日简报（简版）：今天的安排、即将截止、新到的通知、冲突、待核实数。"""
    cur = now()
    day0 = dt.datetime.combine(cur.astimezone(TZ).date(), dt.time(), TZ)
    day1 = day0 + dt.timedelta(days=1)
    from .reminders import in_mode
    evs = [e for e in db.scalars(select(Event).where(Event.user_id == u.id, Event.cancelled.is_(False)))
           if in_mode(u, e.job)]
    todays = [e for e in evs if e.start_at and day0 <= e.start_at < day1]
    due_soon = [e for e in evs if pipeline.status(e) == "待确认" and e.confirm_deadline
                and e.confirm_deadline < cur + dt.timedelta(hours=72)]
    upcoming = [e for e in evs if e.start_at and day1 <= e.start_at < day0 + dt.timedelta(days=8)]
    new = db.scalars(select(Notice).where(Notice.user_id == u.id, Notice.state.in_(("done", "review")),
                                          Notice.created_at >= cur - dt.timedelta(hours=24))
                     .order_by(Notice.received_at.desc())).all()
    conflicts = pipeline.find_conflicts(db, u.id)
    review_n = len(db.scalars(select(Notice.id).where(Notice.user_id == u.id, Notice.state == "review")).all())
    key = lambda e: e.start_at or e.confirm_deadline  # noqa: E731
    return {
        "date": day0.date().isoformat(),
        "today": [_event_brief(e) for e in sorted(todays, key=key)],
        "due_soon": [_event_brief(e) for e in sorted(due_soon, key=lambda e: e.confirm_deadline)],
        "upcoming": [_event_brief(e) for e in sorted(upcoming, key=key)],
        "new_notices": [_notice_brief(n) for n in new[:10]],
        "conflicts": [{"kind": c["kind"], "a": _event_brief(db.get(Event, c["a"])),
                       "b": _event_brief(db.get(Event, c["b"]))} for c in conflicts],
        "review_count": review_n,
        "cards": [_card(c, db) for c in db.scalars(select(Card).where(Card.user_id == u.id, Card.state == "pending")
                                                    .order_by(Card.id.desc()))],
        "quiet": not (todays or due_soon or new or conflicts),
    }


@router.get("/stats")
def stats(days: int = Query(14, ge=7, le=60), u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """「我的」页图表：近 N 天每天整理出的招聘通知数，以及自动跳过的无关邮件数。"""
    day0 = dt.datetime.combine(now().astimezone(TZ).date(), dt.time(), TZ) - dt.timedelta(days=days - 1)
    rows = db.execute(select(Notice.received_at, Notice.state).where(
        Notice.user_id == u.id, Notice.received_at >= day0)).all()
    counts = [0] * days
    skipped = 0
    for at, state in rows:
        if state == "irrelevant":
            skipped += 1
        elif state in ("done", "review"):
            i = (at.astimezone(TZ).date() - day0.date()).days
            if 0 <= i < days:
                counts[i] += 1
    return {"start": day0.date().isoformat(), "counts": counts, "total": sum(counts), "skipped": skipped}


@router.get("/reminders")
def pending_reminders(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """App 拉取：已到点、尚未在手机上显示的提醒。"""
    rows = db.scalars(select(Reminder).where(Reminder.user_id == u.id, Reminder.state == "due")
                      .order_by(Reminder.due_at)).all()
    cur = now()
    return [{"id": r.id, "event_id": r.event_id, "level": r.level, "kind": r.kind, "title": r.title, "body": r.body,
             "due_at": iso(r.due_at), "missed": (cur - r.due_at).total_seconds() > 300} for r in rows]


class Ack(BaseModel):
    ids: list[int]


@router.post("/reminders/ack")
def ack(a: Ack, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    cur = now()
    for r in db.scalars(select(Reminder).where(Reminder.user_id == u.id, Reminder.id.in_(a.ids))):
        if r.state == "due":
            r.state, r.delivered_at = "delivered", cur
            log.info("reminder_delivered", reminder=r.id, delay_s=int((cur - r.due_at).total_seconds()))
    db.commit()
    return {"ok": True}


@router.get("/reminders/upcoming")
def upcoming_reminders(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    rows = db.scalars(select(Reminder).where(Reminder.user_id == u.id, Reminder.state.in_(("scheduled", "muted")))
                      .order_by(Reminder.due_at).limit(50)).all()
    return [{"id": r.id, "event_id": r.event_id, "level": r.level, "title": r.title, "body": r.body,
             "due_at": iso(r.due_at), "muted": r.state == "muted"} for r in rows]


@router.get("/status")
def access_status(u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """接入状态页（02 §2.3.10）：每项能力的状态、原因和替代办法。"""
    from . import llm
    mbs = db.scalars(select(Mailbox).where(Mailbox.user_id == u.id)).all()
    failed = len(db.scalars(select(Notice.id).where(Notice.user_id == u.id, Notice.state == "failed")).all())
    return {
        "mailboxes": [_mb(m) for m in mbs],
        "llm": {"ok": llm.available() and failed == 0, "queued": failed, "name": config.LLM_LABEL,
                "note": "大模型暂时不可用，相关邮件已排队，恢复后自动处理" if failed else "正常"},
        "push": {"ok": False, "note": "测试版暂未接入推送：打开应用或后台每 15 分钟拉取一次提醒；"
                                      + ("紧急和事项提醒会同时发到你的邮箱" if u.email_reminder else "建议开启“提醒同时发到邮箱”")},
        "email_reminder": u.email_reminder,
        "server_time": iso(now()),
    }


# ---------- 卡片与智能体（02 §2.3.5） ----------

RUN_STATE = {"queued": "排队中", "running": "处理中", "waiting": "等你决定", "done": "已完成",
             "stopped": "助手没能处理完，请你手动处理", "failed": "助手暂时不可用，请稍后再试或手动处理"}
STOP_TEXT = {"limit": "处理步骤超出上限", "llm": "大模型服务暂时不可用", "timeout": "截止前没有收到你的选择"}


def _card(c: Card, db: Session) -> dict:
    ev = db.get(Event, c.event_id) if c.event_id else None
    return {"id": c.id, "kind": c.kind, "title": c.title, "state": c.state, "payload": c.payload,
            "answer": c.answer, "result": c.result, "deadline": iso(c.deadline), "created_at": iso(c.created_at),
            "event": _event_brief(ev) if ev else None, "run_id": c.run_id}


def _my_card(db: Session, u: User, cid: int) -> Card:
    c = db.get(Card, cid)
    if c is None or c.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "卡片不存在"})
    return c


@router.get("/cards")
def cards(state: str = "pending", u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    stmt = select(Card).where(Card.user_id == u.id).order_by(Card.id.desc()).limit(50)
    if state != "all":
        stmt = stmt.where(Card.state == state)
    return [_card(c, db) for c in db.scalars(stmt)]


@router.get("/cards/{cid}")
def card_detail(cid: int, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    return _card(_my_card(db, u, cid), db)


class CardAnswer(BaseModel):
    choice: str | None = Field(None, max_length=24)
    text: str | None = Field(None, max_length=500)


@router.post("/cards/{cid}/answer")
def card_answer(cid: int, a: CardAnswer, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """方案卡选一个方案，或回答提问。"""
    c = _my_card(db, u, cid)
    if c.kind == "send_email" or c.state != "pending":
        raise HTTPException(409, {"code": "CARD_CLOSED", "message": "这张卡片已处理或不能这样回应"})
    if c.kind == "options":
        opt = next((o for o in c.payload.get("options", []) if o["key"] == a.choice), None)
        if opt is None:
            raise HTTPException(400, {"code": "BAD_CHOICE", "message": "请选择一个方案"})
        text = f"选择方案「{opt['label']}」" + (f"，补充：{a.text}" if a.text else "")
    else:
        if not a.text:
            raise HTTPException(400, {"code": "EMPTY", "message": "请填写回答"})
        text = a.text
    c.state, c.answer, c.resolved_at = "answered", {"choice": a.choice, "text": a.text}, now()
    _ack_card_reminder(db, c)
    harness.answer(db, c, text)
    return _card(c, db)


class Approve(BaseModel):
    subject: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=4000)


@router.post("/cards/{cid}/approve")
def card_approve(cid: int, a: Approve, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """同意发送。内容有修改时视为新卡片，返回新卡片待再次确认（02 §2.3.5）。"""
    c = _my_card(db, u, cid)
    if c.kind != "send_email" or c.state != "pending":
        raise HTTPException(409, {"code": "CARD_CLOSED", "message": "这张卡片已处理"})
    p = dict(c.payload)
    edited = (a.subject is not None and a.subject != p["subject"]) or (a.body is not None and a.body != p["body"])
    if edited:
        p.update({k: v for k, v in (("subject", a.subject), ("body", a.body)) if v is not None})
        n = Card(user_id=u.id, run_id=c.run_id, event_id=c.event_id, kind="send_email", title=c.title, payload=p,
                 deadline=c.deadline)
        db.add(n)
        db.flush()
        c.state, c.resolved_at, c.result = "rejected", now(), f"已修改为新卡片 #{n.id}"
        run = db.get(AgentRun, c.run_id) if c.run_id else None
        if run is not None and run.wait_card_id == c.id:
            run.wait_card_id = n.id
        _ack_card_reminder(db, c)
        db.commit()
        return {"sent": False, "card": _card(n, db)}
    if tools.placeholder(p["body"]):
        raise HTTPException(400, {"code": "NEED_EDIT", "message": f"正文里还有未填写的内容 {tools.placeholder(p['body'])}，请修改后再发送"})
    c.state = "approved"
    db.flush()
    try:
        sm = mailer.send_card(db, u, c)
    except mailer.SendError as e:
        db.commit()
        raise HTTPException(400, {"code": "SEND_FAILED", "message": str(e)}) from e
    _ack_card_reminder(db, c)
    harness.answer(db, c, "学生已同意，邮件" + ("已作为演示数据记录（未真实发出）" if sm.simulated else "已发送") + "。")
    return {"sent": True, "simulated": sm.simulated, "card": _card(c, db)}


@router.post("/cards/{cid}/reject")
def card_reject(cid: int, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    c = _my_card(db, u, cid)
    if c.state != "pending":
        raise HTTPException(409, {"code": "CARD_CLOSED", "message": "这张卡片已处理"})
    c.state, c.resolved_at = "rejected", now()
    _ack_card_reminder(db, c)
    harness.answer(db, c, "学生拒绝了这张卡片（不发送 / 不采用）。")
    return _card(c, db)


def _ack_card_reminder(db: Session, c: Card) -> None:
    for r in db.scalars(select(Reminder).where(Reminder.kind == f"card:{c.id}", Reminder.state.in_(("scheduled", "due")))):
        r.state = "delivered" if r.state == "due" else "cancelled"


class Help(BaseModel):
    text: str = Field(min_length=2, max_length=500)


@router.post("/events/{eid}/help")
def event_help(eid: int, h: Help, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """学生主动求助：唤起智能体。"""
    e = db.get(Event, eid)
    if e is None or e.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "事项不存在"})
    import secrets
    run = harness.trigger(db, u.id, "help", [e.id], f"help:{e.id}:{secrets.token_hex(4)}", note=h.text)
    db.commit()
    return {"id": run.id, "state": "queued", "state_text": RUN_STATE["queued"]}


@router.get("/runs/{rid}")
def run_detail(rid: int, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    r = db.get(AgentRun, rid)
    if r is None or r.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "不存在"})
    return {"id": r.id, "trigger": r.trigger, "state": r.state, "state_text": RUN_STATE.get(r.state, r.state),
            "summary": r.summary if r.state == "done" else None, "wait_card_id": r.wait_card_id,
            "reason": STOP_TEXT.get((r.stop_reason or "").split(":")[0]) if r.state in ("stopped", "failed") else None}


class PageRead(BaseModel):
    url: str = Field(max_length=2000, pattern=r"^https?://")
    text: str = Field(min_length=2, max_length=20000)


@router.post("/events/{eid}/page")
def event_page(eid: int, p: PageRead, u: User = Depends(user_dep), db: Session = Depends(db_dep)):
    """内置浏览器读取结果：学生主动点"读取结果"并同意后上传页面可见文字，识别后写回事项（02 §2.3.8）。"""
    from . import llm, tools
    e = db.get(Event, eid)
    if e is None or e.user_id != u.id:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "事项不存在"})
    cur = now().astimezone(TZ)
    try:
        r = llm.read_page(json.dumps(tools.brief(e), ensure_ascii=False), p.text, f"{cur:%Y-%m-%d %H:%M}")
    except llm.LLMError as ex:
        raise HTTPException(503, {"code": "LLM_DOWN", "message": "识别服务暂时不可用，请稍后再试"}) from ex
    changed = []
    if r.get("confirmed") and not e.confirmed:
        e.confirmed = True
        db.add(Change(event_id=e.id, field="confirmed", old="否", new="是", by="page"))
        changed.append("已确认")
    if r.get("cancelled") and not e.cancelled:
        e.cancelled = True
        db.add(Change(event_id=e.id, field="cancelled", old="否", new="是", by="page"))
        changed.append("已取消")
    ns = r.get("new_start")
    if ns:
        try:
            t = dt.datetime.strptime(ns.strip()[:16], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        except ValueError:
            t = None
        if t and t > now() and t != e.start_at:
            db.add(Change(event_id=e.id, field="start_at", old=pipeline._fmt(e.start_at), new=pipeline._fmt(t), by="page"))
            if e.start_at:
                e.previous_start = e.start_at
            e.start_at, e.awaiting_new = t, False
            e.reschedule_requested_at = e.followup_at = None
            changed.append(f"时间改为 {t:%m-%d %H:%M}")
    if changed:
        e.updated_at = now()
        from . import reminders
        reminders.schedule_event(db, u, e)
        pipeline._check_conflicts(db, u, e)
    db.commit()
    log.info("page_read", event=e.id, changed=changed)
    return {"summary": r.get("summary", ""), "changed": changed, "event": _event_full(e, db)}

