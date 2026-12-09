"""预研 2.3：把时间中间形式推算成具体时间（对应 02 §2.3.2 的程序校验规则）。

只依赖标准库。返回 (datetime 或 None, 标记集合)。标记：
- 修正年份：模型填了原文没写的年份，已丢弃后重新推断
- 推算得出：由星期几 / 明天 / 下周等推算出日期，界面提示“请核对”
- 只有日期：开始时间只有日期没有钟点
- 缺日期：只有钟点、推算不出日期 → 待核实
- 星期不符：日期与原文星期几对不上 → 低把握
- 日期不存在：如 2 月 30 日 → 待核实
"""

from __future__ import annotations

import datetime as dt

# 法定节假日（预研只放已确定的；正式版按国务院每年公布的安排维护，含调休上班日）
HOLIDAYS = {dt.date(2027, 1, 1)}


def _is_workday(d: dt.date) -> bool:
    return d.isoweekday() <= 5 and d not in HOLIDAYS


def _add_workdays(start: dt.datetime, n: int) -> dt.datetime:
    d = start
    while n > 0:
        d += dt.timedelta(days=1)
        if _is_workday(d.date()):
            n -= 1
    return d


def _year_written(year: int, text: str) -> bool:
    return str(year) in text or f"{year % 100:02d}年" in text


def resolve(expr: dict | None, received: dt.datetime, kind: str) -> tuple[dt.datetime | None, set[str]]:
    """kind: "start"（开始 / 入场 / 结束）或 "deadline"（确认截止）。received 为带时区的收件时间。"""
    flags: set[str] = set()
    if not expr:
        return None, flags
    g = expr.get
    text = g("text") or ""
    hour, minute = g("hour"), g("minute")
    if hour is not None and minute is None:
        minute = 0
    tz = received.tzinfo

    def at(d: dt.date) -> dt.datetime:
        if hour is not None:
            return dt.datetime(d.year, d.month, d.day, hour, minute, tzinfo=tz)
        if kind == "deadline":
            return dt.datetime(d.year, d.month, d.day, 23, 59, tzinfo=tz)
        flags.add("只有日期")
        return dt.datetime(d.year, d.month, d.day, 0, 0, tzinfo=tz)

    unit, amount = g("rel_unit"), g("rel_amount")
    if unit and amount is not None:
        if unit == "小时":
            return received + dt.timedelta(hours=amount), flags
        if unit in ("天", "工作日"):
            base = received + dt.timedelta(days=amount) if unit == "天" else _add_workdays(received, amount)
            if unit == "天" and amount <= 2:
                flags.add("推算得出")  # 明天 / 后天
            if hour is None:  # “3天内确认”：同一时刻
                return base, flags
            return at(base.date()), flags
        if unit == "周":
            wd = g("weekday")
            if wd is None:
                return received + dt.timedelta(weeks=amount), flags
            monday = received.date() - dt.timedelta(days=received.isoweekday() - 1)
            flags.add("推算得出")
            return at(monday + dt.timedelta(weeks=amount, days=wd - 1)), flags

    month, day, year = g("month"), g("day"), g("year")
    if month and day:
        if year is not None and not _year_written(year, text):
            flags.add("修正年份")
            year = None
        if year is None:
            floor = received.date() - dt.timedelta(days=7)
            year = received.year
            try:
                if dt.date(year, month, day) < floor:
                    year += 1
            except ValueError:
                pass
        try:
            d = dt.date(year, month, day)
        except ValueError:
            flags.add("日期不存在")
            return None, flags
        wd = g("weekday")
        if wd is not None and wd != d.isoweekday():
            flags.add("星期不符")
        return at(d), flags

    wd = g("weekday")
    if wd is not None:  # 只写了“周五”/“本周五”：取本周或之后最近的那一天
        flags.add("推算得出")
        return at(received.date() + dt.timedelta(days=(wd - received.isoweekday()) % 7)), flags

    if hour is not None:
        flags.add("缺日期")
    return None, flags


REVIEW_FLAGS = {"缺日期", "星期不符", "日期不存在", "未能推算"}
# 这几个环节的邀请/改期/提醒，至少该有一个能落到日历上的时间（开始、完成截止或确认截止）
TIMED_STAGES = {"网申", "笔试", "测评", "面试", "体检"}
TIMED_NOTICES = {"邀请", "改期", "提醒"}


def resolve_all(ext: dict, received: dt.datetime) -> dict:
    """对一条抽取结果推算全部时间字段，并给出是否进入待核实。
    不按“缺字段”判：模型常把空字段整个省略，按它判会大面积误报；提前收尾靠下面按内容的两条规则兜住。"""
    out, flags_all = {}, {}
    for f in ("start_at", "latest_entry_at", "end_at", "confirm_deadline"):
        expr = ext.get(f)
        out[f], flags_all[f] = resolve(expr, received, "deadline" if f == "confirm_deadline" else "start")
        if expr and out[f] is None and not flags_all[f] & REVIEW_FLAGS:
            flags_all[f].add("未能推算")  # 写了时间却算不出来，比如只填了年份
    # 时间段"12月7日 14:00-15:00"：结束、最晚入场只写钟点时，沿用开始时间的日期
    if out["start_at"] is not None:
        for f in ("latest_entry_at", "end_at"):
            expr = ext.get(f) or {}
            if out[f] is None and "缺日期" in flags_all[f] and expr.get("hour") is not None:
                st = out["start_at"]
                t = st.replace(hour=expr["hour"], minute=expr.get("minute") or 0)
                if f == "end_at" and t < st:
                    t += dt.timedelta(days=1)  # 跨过午夜
                out[f] = t
                flags_all[f].discard("缺日期")
    # 最晚入场应当紧挨着开始时间；离得太远说明推算错了（如把"开考后15分钟"当成收件后15小时），丢弃
    le = out["latest_entry_at"]
    if le is not None and out["start_at"] is not None and abs((le - out["start_at"]).total_seconds()) > 3 * 3600:
        out["latest_entry_at"] = None
        flags_all["latest_entry_at"].add("入场时间存疑")
    # 一致性检查
    s, c = out["start_at"], out["confirm_deadline"]
    if s and c and c > s:
        flags_all["confirm_deadline"].add("截止晚于开始")
    e = out["end_at"]
    if s and e and e < s:
        flags_all["end_at"].add("结束早于开始")
    key = ("start_at", "confirm_deadline")
    reasons = []
    if any(flags_all[f] & REVIEW_FLAGS for f in key) or "未能推算" in flags_all["end_at"]:
        reasons.append("时间有疑点")
    if "截止晚于开始" in flags_all["confirm_deadline"]:
        reasons.append("截止晚于开始")
    if ext.get("confidence") == "低" and any(ext.get(f) for f in key):
        reasons.append("模型把握低")
    if (ext.get("stage") in TIMED_STAGES and ext.get("notice_type") in TIMED_NOTICES
            and not any(out[f] for f in ("start_at", "end_at", "confirm_deadline"))):
        reasons.append("缺关键时间")
    return {
        "resolved": {k: v.strftime("%Y-%m-%dT%H:%M") if v else None for k, v in out.items()},
        "flags": {k: sorted(v) for k, v in flags_all.items() if v},
        "needs_review": bool(reasons),
        "review_reasons": reasons,
    }

