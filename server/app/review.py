"""待核实（02 §2.2.2、§2.3.3）：给出可能的岗位与推算依据，学生一键决定。

options() 只读，生成界面所需的全部内容：
- 拿不准的原因（白话说明）；
- 候选岗位：按依据打分排序，每个候选写明"为什么像"（大模型倾向、公司名、发件域名、岗位名、环节衔接）；
- 时间：每个有疑点的字段给出原文、推算结果、推算依据，以及可直接点选的备选时间。
"""

from __future__ import annotations

import datetime as dt
import difflib
from email.utils import parseaddr
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import pipeline, timeparse
from .models import Job, Notice, User

TZ = ZoneInfo("Asia/Shanghai")
WD = "一二三四五六日"

REASON_TEXT = {
    "时间有疑点": "时间推算有疑点，请核对",
    "截止晚于开始": "确认截止晚于开始时间，可能抽取有误",
    "模型把握低": "原文表述含糊，模型把握不高",
    "缺关键时间": "这类通知应当有时间，但没找到",
    "没写公司": "通知里没写公司，不知道归到哪个岗位",
    "岗位归属不确定": "和已有岗位有些像，但拿不准是不是同一个",
}
FLAG_TEXT = {
    "修正年份": "原文没写年份，按收信日期取最近的将来",
    "推算得出": "由“明天 / 周几 / 下周”等说法推算出日期",
    "只有日期": "原文没写几点",
    "缺日期": "原文只写了几点，没写哪一天",
    "星期不符": "写的日期和星期几对不上",
    "日期不存在": "写的日期不存在",
    "未能推算": "写了时间，但推算不出具体日期",
    "截止晚于开始": "确认截止晚于开始时间",
    "结束早于开始": "结束时间早于开始时间",
    "入场时间存疑": "最晚入场时间离开始时间太远，已丢弃",
}
FIELD_LABEL = {"start_at": "开始时间", "end_at": "结束 / 完成截止", "confirm_deadline": "确认截止"}
PUBLIC_MAIL = {"qq.com", "163.com", "126.com", "gmail.com", "outlook.com", "hotmail.com", "sina.com", "sohu.com",
               "139.com", "foxmail.com", "yeah.net", "icloud.com"}
PROBLEM_FLAGS = timeparse.REVIEW_FLAGS | {"截止晚于开始", "结束早于开始"}


def _day(d: dt.date) -> str:
    return f"{d.month}月{d.day}日（周{WD[d.isoweekday() - 1]}）"


def _label(t: dt.datetime) -> str:
    return f"{_day(t.date())} {t:%H:%M}"


def _iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M")


def _domain(sender: str | None) -> str | None:
    a = parseaddr(sender or "")[1].lower()
    d = a.split("@")[-1] if "@" in a else None
    return None if d in PUBLIC_MAIL else d


def _similar(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if len(min(a, b, key=len)) >= 2 and (a in b or b in a):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.6


# ---------- 候选岗位 ----------

def job_candidates(db: Session, user: User, notice: Notice) -> tuple[list[dict], list[dict]]:
    """返回 (候选岗位, 其他岗位)。候选按得分排序，最多 5 个。"""
    ext = notice.extraction or {}
    c, p = pipeline.norm(ext.get("company")), pipeline.norm_position(ext.get("position"))
    hint = notice.review_hint or {}
    dom = _domain(notice.sender)
    jobs = db.scalars(select(Job).where(Job.user_id == user.id).order_by(Job.updated_at.desc()).limit(60)).all()
    stage = ext.get("stage")
    scored = []
    for j in jobs:
        score, why = 0, []
        if notice.job_id == j.id:
            score += 120
            why.append("目前已按名称归入这个岗位")
        if hint.get("job_id") == j.id:
            score += 100
            why.append("大模型倾向于是同一岗位" + (f"：{hint['reason']}" if hint.get("reason") else ""))
        jc, jp = j.norm_key.split("|")[0], pipeline.norm_position(j.position)
        if c and jc == c:
            score += 50
            why.append("公司名相同")
        elif c and _similar(c, jc):
            score += 30
            why.append(f"公司名相近（{j.company}）")
        if dom and any(_domain(n.sender) == dom for n in db.scalars(select(Notice).where(Notice.job_id == j.id).limit(20))):
            score += 40
            why.append(f"来自同一发件域名 {dom}")
        if p and jp:
            if jp == p:
                score += 20
                why.append("岗位名相同")
            elif _similar(p, jp):
                score += 10
                why.append(f"岗位名相近（{j.position}）")
        if (score and stage in pipeline.STAGE_ORDER and j.stage in pipeline.STAGE_ORDER
                and 0 < pipeline.STAGE_ORDER.index(stage) - pipeline.STAGE_ORDER.index(j.stage) <= 2):
            score += 5
            why.append(f"环节衔接（{j.stage} → {stage}）")
        scored.append((score, j, why))
    scored.sort(key=lambda x: -x[0])

    def brief(j: Job, why: list[str], score: int) -> dict:
        return {"id": j.id, "company": j.company, "position": j.position, "stage": j.stage, "job_type": j.job_type,
                "why": why, "score": score}
    cands = [brief(j, why, s) for s, j, why in scored if s > 0][:5]
    picked = {x["id"] for x in cands}
    others = [brief(j, [], 0) for _, j, _ in scored if j.id not in picked][:8]
    return cands, others


# ---------- 时间 ----------

def _received(notice: Notice) -> dt.datetime:
    return notice.received_at.astimezone(TZ)


def _alternatives(field: str, expr: dict, guess: dt.datetime | None, flags: set[str], notice: Notice,
                  res: dict) -> list[dict]:
    alts: list[dict] = []
    rec = _received(notice)
    hour, minute = expr.get("hour"), expr.get("minute") or 0
    if guess is not None and "日期不存在" not in flags:
        alts.append({"value": _iso(guess), "label": f"按推算：{_label(guess)}"})
    if "星期不符" in flags and guess is not None and expr.get("weekday"):
        wd = expr["weekday"]
        offs = sorted(range(-3, 4), key=abs)
        d = next(guess.date() + dt.timedelta(days=o) for o in offs
                 if (guess.date() + dt.timedelta(days=o)).isoweekday() == wd)
        t = guess.replace(year=d.year, month=d.month, day=d.day)
        alts[0]["label"] = f"按写的日期：{_label(guess)}"
        alts.append({"value": _iso(t), "label": f"按写的星期：{_label(t)}"})
    if "缺日期" in flags and hour is not None:
        start = (res.get("resolved") or {}).get("start_at")
        if field != "start_at" and start:
            s = dt.datetime.fromisoformat(start)
            t = s.replace(hour=hour, minute=minute)
            alts.append({"value": _iso(t), "label": f"与开始同一天：{_label(t)}"})
        for i, name in enumerate(("今天", "明天", "后天")):
            d = rec.date() + dt.timedelta(days=i)
            t = dt.datetime(d.year, d.month, d.day, hour, minute)
            if t > rec.replace(tzinfo=None):
                alts.append({"value": _iso(t), "label": f"{name}（按收信日期）：{_label(t)}"})
    if field == "confirm_deadline" and "截止晚于开始" in flags:
        alts.append({"value": None, "label": "不需要确认 / 不设截止"})
    seen, out = set(), []
    for a in alts:
        if a["value"] not in seen:
            seen.add(a["value"])
            out.append(a)
    return out[:4]


def time_items(notice: Notice) -> list[dict]:
    ext = notice.extraction or {}
    res = notice.resolved or {}
    resolved, flags_all = res.get("resolved") or {}, res.get("flags") or {}
    reasons = set(notice.review_reasons or [])
    rec = _received(notice)
    out = []
    for f in ("start_at", "confirm_deadline", "end_at"):
        expr = ext.get(f) or {}
        flags = set(flags_all.get(f, []))
        show = bool(flags & PROBLEM_FLAGS) or ("模型把握低" in reasons and expr.get("text"))
        if f == "start_at" and "缺关键时间" in reasons:
            show = True
        if not show:
            continue
        g = resolved.get(f)
        guess = dt.datetime.fromisoformat(g) if g else None
        basis = [f"收信时间 {_label(rec.replace(tzinfo=None))}"]
        if expr.get("text"):
            basis.insert(0, f"原文写的是“{expr['text']}”")
        else:
            basis.insert(0, "原文没有找到这个时间")
        basis += [FLAG_TEXT.get(x, x) for x in sorted(flags)]
        if guess is not None:
            basis.append(f"推算结果 {_label(guess)}")
        out.append({"field": f, "label": FIELD_LABEL[f], "text": expr.get("text"), "guess": g,
                    "flags": sorted(flags), "basis": "；".join(basis) + "。",
                    "alternatives": _alternatives(f, expr, guess, flags, notice, res),
                    "required": f == "start_at" and ("缺关键时间" in reasons or bool(flags & timeparse.REVIEW_FLAGS))})
    return out


def options(db: Session, user: User, notice: Notice) -> dict:
    ext = notice.extraction or {}
    reasons = list(notice.review_reasons or [])
    cands, others = job_candidates(db, user, notice)
    need_job = notice.job_id is None
    hint = notice.review_hint or {}
    return {
        "reasons": [{"key": r, "text": REASON_TEXT.get(r, r)} for r in reasons],
        "need_job": need_job,
        "current_job": next((c for c in cands if c["id"] == notice.job_id), None),
        "suggested_job_id": hint.get("job_id") or (cands[0]["id"] if cands and need_job and cands[0]["score"] >= 40 else None),
        "candidates": cands,
        "others": others,
        "new_job": {"company": ext.get("company"), "position": ext.get("position")} if ext.get("company") else None,
        "times": time_items(notice),
        "evidence": {k: v for k, v in (ext.get("evidence") or {}).items() if v},
    }
