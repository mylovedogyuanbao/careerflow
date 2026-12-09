"""工作流：相关性判断 → 抽取 → 程序校验 → 归并 → 冲突检测 → 提醒排期（02 §2.1.5、§2.3.1～2.3.4）。"""

from __future__ import annotations

import datetime as dt
import re
import threading
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import llm, logutil, reminders, rules, timeparse
from .models import Alias, Change, Event, Job, Notice, User, now

log = logutil.get("flow")
TZ = ZoneInfo("Asia/Shanghai")

STAGE_ORDER = ["网申", "笔试", "测评", "面试", "体检", "Offer"]
TIMED_STAGES = {"网申", "笔试", "测评", "面试", "体检", "Offer", "其他"}
DEFAULT_DURATION = {"面试": 60, "笔试": 120, "测评": 120}  # 没写结束时间时的估算（分钟），02 §2.3.4
TIME_FIELDS = ("start_at", "latest_entry_at", "end_at", "confirm_deadline")
COPY_FIELDS = ("confirm_method", "confirm_url", "reschedule_rule", "contact", "location")


# ---------- 规范化 ----------

_SUFFIX = re.compile(r"(股份有限公司|有限责任公司|有限公司|集团|公司|招聘团队|招聘组|校园招聘|HR|人力资源部)$")
_PUNCT = re.compile(r"[\s·•\-—_()（）\[\]【】「」《》,，.。/、:：]+")


def norm(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"[（(]中国[)）]", "", s.strip())
    s = _PUNCT.sub("", s).lower()
    for _ in range(2):
        s = _SUFFIX.sub("", s)
    return s


def norm_position(s: str | None) -> str:
    s = norm(s)
    return re.sub(r"(岗位|职位|岗)$", "", s)


# ---------- 入口 ----------

_busy: set[int] = set()
_busy_lock = threading.Lock()


def process(db: Session, notice: Notice) -> None:
    """处理一条新通知。失败时标为 failed，由定时任务稍后重试（02 §2.3.10）。
    同一条通知同一时间只处理一次（导入线程、邮箱同步与定时重试可能同时拿到它）。"""
    with _busy_lock:
        if notice.id in _busy:
            log.info("process_skip_busy", notice=notice.id)
            return
        _busy.add(notice.id)
    try:
        _process(db, notice)
    except Exception as e:  # noqa: BLE001  任何意外都不能让通知停在"新"状态而无人知道
        log.exception("process_crash", notice=notice.id, error=type(e).__name__)
        db.rollback()
        n = db.get(Notice, notice.id)
        if n is not None:
            n.state = "failed"
            n.relevance_reason = f"处理出错：{type(e).__name__}"[:250]
            db.commit()
    finally:
        with _busy_lock:
            _busy.discard(notice.id)


def _process(db: Session, notice: Notice) -> None:
    logutil.trace_var.set(notice.trace_id)
    user = db.get(User, notice.user_id)
    notice.attempts += 1
    n = {"sender": notice.sender, "subject": notice.subject, "body": notice.body, "folder": notice.folder,
         "received_local": notice.received_at.astimezone(TZ).strftime("%Y-%m-%d %H:%M（%a）")}
    try:
        # 1 相关性判断：回复链 → 规则 → 大模型；学生主动分享的不再判断
        reply_job = _reply_chain_job(db, notice)
        if notice.source == "share":
            relevant, by, reason = True, "share", "学生分享导入"
        elif reply_job:
            relevant, by, reason = True, "rule:reply_chain", "与已归档邮件同一回复链"
        else:
            relevant, by = rules.quick_judge(notice.sender, notice.subject, notice.body, set())
            reason = by
            if relevant is None:
                r = llm.judge_relevance(n)
                relevant, by, reason = r.relevant, "llm", r.reason
        notice.relevance_by, notice.relevance_reason = by, reason[:250]
        log.info("relevance", notice=notice.id, by=by, relevant=relevant)
        if not relevant:
            notice.state, notice.body = "irrelevant", None  # 无关邮件不保存正文
            db.commit()
            return

        # 2 抽取 + 程序推算
        ext, issues = llm.extract(n)
        ext_d = ext.model_dump()
        res = timeparse.resolve_all(ext_d, notice.received_at.astimezone(TZ))
        notice.extraction, notice.resolved = ext_d, res
        log.info("extracted", notice=notice.id, stage=ext.stage, type=ext.notice_type, issues=len(issues),
                 review=res["review_reasons"])

        # 3 归并
        reasons = list(res["review_reasons"])
        job = reply_job or _match_job(db, notice.user_id, ext)
        if job is None and not ext.company:
            reasons.append("没写公司")
        if job is None and ext.company:
            job, unsure = _llm_match(db, notice, ext)
            if unsure:
                reasons.append("岗位归属不确定")
        if job is None and ext.company and "岗位归属不确定" not in reasons:
            job = Job(user_id=notice.user_id, company=ext.company.strip(), position=(ext.position or None),
                      norm_key=f"{norm(ext.company)}|{norm_position(ext.position)}",
                      job_type=ext.job_type or "未分类")
            db.add(job)
            db.flush()
            log.info("merge", level="new_job", job=job.id)
        event = None
        if job is not None:
            notice.job_id = job.id
            _update_job(job, ext)
            event = _merge_event(db, user, job, notice, ext_d, res)
            if event is not None:
                notice.event_id = event.id
        notice.review_reasons = reasons
        notice.state = "review" if reasons else "done"
        db.flush()
        if event is not None:
            reminders.schedule_event(db, user, event)
            _check_conflicts(db, user, event)
            if ext.notice_type == "取消" and event.reschedule_requested_at is not None:
                from . import harness  # 改期申请后收到取消：交智能体判断是"原时间作废"还是流程终止（02 §2.3.4）
                harness.trigger(db, user.id, "cancel", [event.id], f"cancel:{notice.id}")
        reminders.new_notice(db, user, notice, job, event)
        db.commit()
    except llm.LLMError as e:
        db.rollback()
        notice = db.get(Notice, notice.id)
        notice.state = "failed"
        notice.attempts = max(notice.attempts, 1)
        notice.relevance_reason = f"大模型调用失败：{e}"[:250]
        db.commit()
        log.warning("llm_failed", notice=notice.id, error=str(e))


def _reply_chain_job(db: Session, notice: Notice) -> Job | None:
    ids = set(re.findall(r"<[^>]+>", f"{notice.in_reply_to or ''} {notice.references or ''}"))
    if not ids:
        return None
    hit = db.scalars(select(Notice).where(Notice.user_id == notice.user_id, Notice.message_id.in_(ids),
                                          Notice.job_id.is_not(None))).first()
    return db.get(Job, hit.job_id) if hit else None


def _match_job(db: Session, user_id: int, ext) -> Job | None:
    """岗位级归并（02 §2.3.3）：名称一致 → 已沉淀的别名 → 公司一致且一方没写岗位。"""
    c = norm(ext.company)
    if not c:
        return None
    p = norm_position(ext.position)
    for key in (f"{c}|{p}", f"{c}|"):
        al = db.scalars(select(Alias).where(Alias.user_id == user_id, Alias.key == key)).first()
        if al is not None and (j := db.get(Job, al.job_id)) is not None:
            log.info("merge", level="alias", job=j.id)
            return j
    jobs = db.scalars(select(Job).where(Job.user_id == user_id, Job.norm_key.like(f"{c}|%"))).all()
    for j in jobs:
        if j.norm_key == f"{c}|{p}":
            return j
    if len(jobs) == 1 and (not p or not jobs[0].position):
        return jobs[0]
    if not p and jobs:  # 没写岗位：归到最近更新的同公司岗位
        return max(jobs, key=lambda j: j.updated_at)
    return None


def add_alias(db: Session, user_id: int, job: Job, company: str | None, position: str | None, by: str) -> None:
    key = f"{norm(company)}|{norm_position(position)}"
    if not norm(company) or key == job.norm_key:
        return
    if db.scalars(select(Alias.id).where(Alias.user_id == user_id, Alias.key == key)).first() is None:
        db.add(Alias(user_id=user_id, job_id=job.id, key=key, by=by))
        log.info("alias_added", job=job.id, by=by)


def _llm_match(db: Session, notice: Notice, ext) -> tuple[Job | None, bool]:
    """规则归不上时交大模型，结合已有岗位列表判断；判为已有岗位时沉淀别名。返回 (岗位, 是否拿不准)。"""
    jobs = db.scalars(select(Job).where(Job.user_id == notice.user_id).order_by(Job.updated_at.desc()).limit(60)).all()
    if not jobs or not llm.available():
        return None, False
    d = llm.match_job(ext.company, ext.position, ext.stage, notice.subject,
                      [{"id": j.id, "company": j.company, "position": j.position} for j in jobs])
    log.info("merge_llm", decision=d.get("decision"), job=d.get("job_id"))
    if d.get("decision") == "existing":
        job = db.get(Job, d["job_id"])
        add_alias(db, notice.user_id, job, ext.company, ext.position, "llm")
        return job, False
    if d.get("decision") == "unsure":
        ids = {j.id for j in jobs}
        notice.review_hint = {"job_id": d.get("job_id") if d.get("job_id") in ids else None,
                              "reason": (d.get("reason") or "")[:120]}
        return None, True
    return None, False


def _update_job(job: Job, ext) -> None:
    if not job.position and ext.position:
        job.position = ext.position
        job.norm_key = f"{job.norm_key.split('|')[0]}|{norm_position(ext.position)}"
    if job.job_type == "未分类" and ext.job_type in ("校招", "实习"):
        job.job_type = ext.job_type
    if ext.stage in STAGE_ORDER:
        if job.stage not in STAGE_ORDER or STAGE_ORDER.index(ext.stage) >= STAGE_ORDER.index(job.stage):
            job.stage = ext.stage
    if ext.stage == "Offer":  # 发 Offer 的信有时写成"邀请你接受"，按环节判断更稳
        job.result = "Offer"
    elif ext.notice_type == "结果" and job.result != "Offer":
        job.result = "已出结果"
    job.updated_at = now()


def _times(res: dict) -> dict[str, dt.datetime | None]:
    out = {}
    for f in TIME_FIELDS:
        v = res["resolved"].get(f)
        out[f] = dt.datetime.fromisoformat(v).replace(tzinfo=TZ) if v else None
    return out


def _fmt(t: dt.datetime | None) -> str | None:
    return t.astimezone(TZ).strftime("%Y-%m-%d %H:%M") if t else None


def _set(db: Session, ev: Event, field: str, value, notice_id: int) -> None:
    old = getattr(ev, field)
    if old == value:
        return
    if ev.id is not None and old is not None:
        db.add(Change(event_id=ev.id, field=field, old=_fmt(old) if isinstance(old, dt.datetime) else str(old)[:250],
                      new=_fmt(value) if isinstance(value, dt.datetime) else (str(value)[:250] if value is not None else None),
                      by="notice", notice_id=notice_id))
    setattr(ev, field, value)


def round_name(s: str | None) -> str | None:
    """轮次名统一写法：去空白，"hr面"→"HR面"；过长的不是轮次名，丢弃。"""
    if not s:
        return None
    s = "".join(s.split()).replace("hr", "HR").replace("Hr", "HR")
    return s if 0 < len(s) <= 12 else None


def _merge_event(db: Session, user: User, job: Job, notice: Notice, ext: dict, res: dict) -> Event | None:
    """事项级归并：改期写新时间并保留原时间；取消标为已取消；重复通知补全同一事项。"""
    t = _times(res)
    ntype, stage = ext.get("notice_type"), ext.get("stage") or "其他"
    rnd = round_name(ext.get("round"))
    has_time = any(t.values())
    events = sorted((e for e in job.events if not e.cancelled), key=lambda e: e.start_at or e.created_at)

    def same_stage():
        """改期、取消挂到哪个事项：同环节且同轮次的优先（"一面改期"不能改到二面上），其次同环节最近的一个。"""
        cand = [e for e in events if e.stage == stage]
        if rnd:
            cand = [e for e in cand if e.round == rnd] or [e for e in cand if not e.round] or cand
        cand = cand or events
        return cand[-1] if cand else None

    if ntype in ("改期", "取消"):
        target = same_stage()
        if ntype == "取消":
            if target is None:
                return None
            target.cancelled = True
            db.add(Change(event_id=target.id, field="cancelled", old="否", new="是", by="notice", notice_id=notice.id))
            target.updated_at = now()
            log.info("merge", level="cancel", event=target.id)
            return target
        if target is not None and t["start_at"]:
            if target.start_at and target.start_at != t["start_at"]:
                target.previous_start = target.start_at
            _fill(db, target, ext, res, t, notice.id, overwrite=True)
            log.info("merge", level="reschedule", event=target.id)
            return target
    if not has_time and not ext.get("confirm_url"):
        return None  # 没有可落到日历上的内容：只归到岗位
    for e in events:
        if e.stage != stage or (rnd and e.round and e.round != rnd):
            continue  # 不同轮次（如一面与二面）是不同事项
        if e.start_at is None or t["start_at"] is None or e.start_at == t["start_at"]:
            _fill(db, e, ext, res, t, notice.id, overwrite=False)
            log.info("merge", level="same_event", event=e.id)
            return e
    ev = Event(user_id=user.id, job_id=job.id, stage=stage, source_notice_id=notice.id)
    job.events.append(ev)
    _fill(db, ev, ext, res, t, notice.id, overwrite=True)
    db.flush()
    log.info("merge", level="new_event", event=ev.id)
    return ev


def _fill(db: Session, ev: Event, ext: dict, res: dict, t: dict, notice_id: int, overwrite: bool) -> None:
    for f in TIME_FIELDS:
        if t[f] is not None and (overwrite or getattr(ev, f) is None):
            _set(db, ev, f, t[f], notice_id)
    if t["start_at"] is not None and (ev.awaiting_new or ev.reschedule_requested_at):
        # 收到新安排：结束"等待新安排"与改期跟进计时
        ev.awaiting_new, ev.reschedule_requested_at, ev.followup_at = False, None, None
        ev.cancelled = False
    for f in COPY_FIELDS:
        v = ext.get(f)
        if v and (overwrite or not getattr(ev, f)):
            _set(db, ev, f, v, notice_id)
    if ext.get("prep_items"):
        ev.prep_items = sorted(set((ev.prep_items or []) + ext["prep_items"]))
    ev.evidence = {**(ev.evidence or {}), **{k: v for k, v in (ext.get("evidence") or {}).items() if v}}
    ev.flags = {**(ev.flags or {}), **res.get("flags", {})}
    if (r := round_name(ext.get("round"))) and (overwrite or not ev.round):
        ev.round = r
    ev.confidence = ext.get("confidence") or ev.confidence
    ev.updated_at = now()


# ---------- 事项状态与冲突 ----------

def interval(e: Event) -> tuple[dt.datetime, dt.datetime] | None:
    if e.start_at is None:
        return None
    end = e.end_at if e.end_at and e.end_at > e.start_at else e.start_at + dt.timedelta(minutes=DEFAULT_DURATION.get(e.stage, 60))
    return e.start_at, end


def find_conflicts(db: Session, user_id: int) -> list[dict]:
    evs = db.scalars(select(Event).where(Event.user_id == user_id, Event.cancelled.is_(False),
                                         Event.awaiting_new.is_(False), Event.start_at.is_not(None))).all()
    cur = now()
    gap = dt.timedelta(minutes=30)
    iv = sorted(((interval(e), e) for e in evs if interval(e)[1] > cur), key=lambda x: (x[0][0], x[1].id))
    out = []
    for i, ((a0, a1), a) in enumerate(iv):  # 按开始时间排序后只看开始于 a 结束 30 分钟内的事项
        for (b0, b1), b in iv[i + 1:]:
            if b0 >= a1 + gap:
                break
            kind = "clash" if b0 < a1 and a0 < b1 else "tight"
            out.append({"a": a.id, "b": b.id, "kind": kind})
    return out


def _check_conflicts(db: Session, user: User, ev: Event) -> None:
    from . import harness
    for c in find_conflicts(db, user.id):
        if ev.id in (c["a"], c["b"]):
            other = db.get(Event, c["b"] if c["a"] == ev.id else c["a"])
            reminders.conflict(db, user, ev, other, c["kind"])
            if c["kind"] == "clash":  # 重叠才唤起智能体；"时间紧张"只提醒
                harness.trigger(db, user.id, "conflict", [ev.id, other.id],
                                f"conflict:{min(ev.id, other.id)}-{max(ev.id, other.id)}")


def status(e: Event, at: dt.datetime | None = None) -> str:
    """只依据日期和明确的通知计算，不推断是否通过（02 §2.3.3）。"""
    at = at or now()
    if e.cancelled:
        return "已取消"
    if e.awaiting_new:
        return "等待新安排"
    needs_confirm = e.confirm_method in ("点链接", "回复邮件") and not e.confirmed
    if needs_confirm and e.confirm_deadline:
        if e.confirm_deadline < at:
            return "已截止"
        return "待确认"
    if e.start_at is None:
        if e.end_at:  # 只有完成截止，如测评
            return "已截止" if e.end_at < at else "待完成"
        return "时间待定"
    iv = interval(e)
    if iv[1] < at:
        return "已结束"
    if e.start_at.astimezone(TZ).date() == at.astimezone(TZ).date():
        return "今日进行"
    return "待确认" if needs_confirm else "待参加"


class ReviewError(Exception):
    pass


def resolve_review(db: Session, notice: Notice, *, ignore: bool = False, job_id: int | None = None,
                   new_job: bool = False, company: str | None = None, position: str | None = None,
                   times: dict[str, dt.datetime | None] | None = None) -> None:
    """学生在待核实中一键决定（02 §2.3.3）：忽略；归入某个候选岗位或新建岗位；采用某个备选时间或自己填写。
    times: 字段 → 时间（None 表示清除该字段）。选择并入已有岗位时，这个写法沉淀为别名。"""
    user = db.get(User, notice.user_id)
    if ignore:
        notice.state, notice.review_hint = "ignored", None
        db.commit()
        return
    times = times or {}
    ext0 = notice.extraction or {}
    ext = dict(ext0)
    if company:
        ext["company"], ext["position"] = company, position or ext.get("position")
    res = notice.resolved or {"resolved": {}, "flags": {}}
    res = {**res, "resolved": dict(res.get("resolved") or {}), "flags": dict(res.get("flags") or {})}
    for f, v in times.items():
        res["resolved"][f] = v.astimezone(TZ).strftime("%Y-%m-%dT%H:%M") if v else None
        res["flags"].pop(f, None)
    from .schema import Extraction
    e = Extraction.model_validate(ext)
    chose_existing = False
    if job_id:
        job = db.get(Job, job_id)
        chose_existing = True
    elif new_job or company:
        job = None if new_job else _match_job(db, user.id, e)
        if job is None:
            if not e.company:
                raise ReviewError("新建岗位需要公司名")
            job = Job(user_id=user.id, company=e.company.strip(), position=e.position or None,
                      norm_key=f"{norm(e.company)}|{norm_position(e.position)}", job_type=e.job_type or "未分类")
            db.add(job)
            db.flush()
    elif notice.job_id:
        job = db.get(Job, notice.job_id)
    else:
        job = _match_job(db, user.id, e)
    if job is None:
        raise ReviewError("请先选择这条通知属于哪个岗位")
    job.touched = True
    if chose_existing and ext0.get("company"):
        add_alias(db, user.id, job, ext0.get("company"), ext0.get("position"), "student")  # 学生选择并入：沉淀别名
    notice.job_id = job.id
    _update_job(job, e)
    ev = db.get(Event, notice.event_id) if notice.event_id else None
    if ev is not None:
        if ev.job_id != job.id:
            ev.job_id = job.id
        for f, v in times.items():
            old = getattr(ev, f)
            if old != v:
                db.add(Change(event_id=ev.id, field=f, old=_fmt(old), new=_fmt(v), by="student", notice_id=notice.id))
                setattr(ev, f, v)
        ev.flags = {k: v for k, v in (ev.flags or {}).items() if k not in times}
    else:
        ev = _merge_event(db, user, job, notice, ext, res)
        if ev:
            notice.event_id = ev.id
    if ev:
        ev.confidence = "高"
        ev.updated_at = now()
        db.flush()
        reminders.schedule_event(db, user, ev)
        _check_conflicts(db, user, ev)
    notice.state, notice.review_reasons, notice.review_hint = "done", [], None
    notice.resolved = res
    db.commit()
    log.info("review_resolved", notice=notice.id, job=job.id, event=ev.id if ev else None, times=sorted(times))


def pending_retry(db: Session) -> list[Notice]:
    """失败的，以及停在"新"状态超过 2 分钟的（服务重启或处理线程意外中断）；刚到、正在处理的不碰。"""
    stale = now() - dt.timedelta(minutes=2)
    return db.scalars(select(Notice).where(
        or_(Notice.state == "failed", (Notice.state == "new") & (Notice.created_at < stale)),
        Notice.attempts < 6)).all()
