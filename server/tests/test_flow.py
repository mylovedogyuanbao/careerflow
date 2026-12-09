"""工作流单元测试：用假的大模型输出，检验时间推算、归并（改期 / 取消 / 重复）、冲突检测与提醒排期。

运行：cd server && .venv/bin/python -m pytest -q
"""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from zoneinfo import ZoneInfo

os.environ["YY_DATA_DIR"] = tempfile.mkdtemp(prefix="yy-test-")
os.environ["YY_MAIL_SYNC"] = "0"

import pytest  # noqa: E402

from app import llm, pipeline, reminders  # noqa: E402
from app.models import Event, Job, Notice, Reminder, SessionLocal, User, init_db  # noqa: E402
from app.schema import Extraction, Relevance  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")


def T(text=None, **kw):
    return {"text": text or "x", "year": None, "month": None, "day": None, "weekday": None, "hour": None,
            "minute": None, "rel_amount": None, "rel_unit": None, **kw}


def ext(**kw):
    base = {"company": None, "position": None, "stage": None, "job_type": "未分类", "notice_type": "邀请",
            "start_at": None, "latest_entry_at": None, "end_at": None, "confirm_method": None, "confirm_url": None,
            "confirm_deadline": None, "reschedule_rule": None, "contact": None, "location": None, "prep_items": [],
            "evidence": {}, "confidence": "高"}
    base.update(kw)
    return Extraction.model_validate(base)


@pytest.fixture()
def db(monkeypatch):
    init_db()
    s = SessionLocal()
    for t in (Reminder, Notice, Event, Job, User):
        s.query(t).delete()
    s.commit()
    u = User(username="t", pw_hash="x")
    s.add(u)
    s.commit()
    monkeypatch.setattr(llm, "judge_relevance", lambda n: Relevance(relevant=True, reason="测试"))
    yield s
    s.close()


def feed(db, e: Extraction, received: dt.datetime, **kw) -> Notice:
    import secrets
    n = Notice(user_id=1, source=kw.pop("source", "share"), subject=kw.pop("subject", "测试"), body="正文",
               received_at=received, trace_id="t", message_id=kw.pop("message_id", f"<{secrets.token_hex(4)}@t>"), **kw)
    db.add(n)
    db.commit()
    pipeline.llm.extract = lambda _n: (e, [])
    pipeline.process(db, n)
    db.refresh(n)
    return n


def future(days: int, hour: int = 9) -> dt.datetime:
    d = dt.datetime.now(TZ).date() + dt.timedelta(days=days)
    return dt.datetime(d.year, d.month, d.day, hour, 0, tzinfo=TZ)


def test_invite_reschedule_cancel(db):
    rec = future(-1)
    s1 = future(3, 14)
    n1 = feed(db, ext(company="星河科技有限公司", position="后端开发工程师", stage="面试", job_type="校招",
                      start_at=T(month=s1.month, day=s1.day, hour=14, minute=0),
                      confirm_method="回复邮件", confirm_deadline=T(rel_amount=72, rel_unit="小时")), rec)
    assert n1.state == "done"
    ev = db.get(Event, n1.event_id)
    assert ev.start_at == s1
    assert ev.confirm_deadline == rec + dt.timedelta(hours=72)
    kinds = {r.kind for r in db.query(Reminder).filter_by(event_id=ev.id)}
    assert {"eve", "before_1h", "before_15m", "new"} <= kinds

    # 同一公司写法不同（"星河科技"），改期到次日 10 点 → 挂回原事项，保留原时间
    s2 = future(4, 10)
    n2 = feed(db, ext(company="星河科技", position="后端开发工程师", stage="面试", notice_type="改期",
                      start_at=T(month=s2.month, day=s2.day, hour=10, minute=0)), rec + dt.timedelta(hours=2))
    assert n2.event_id == ev.id
    db.refresh(ev)
    assert ev.start_at == s2 and ev.previous_start == s1
    assert db.query(Job).count() == 1

    # 取消 → 事项标为已取消，未触发的定时提醒撤掉
    n3 = feed(db, ext(company="星河科技", stage="面试", notice_type="取消"), rec + dt.timedelta(hours=3))
    db.refresh(ev)
    assert n3.event_id == ev.id and ev.cancelled
    assert pipeline.status(ev) == "已取消"


def test_rounds_kept_apart_and_steps(db):
    """一面、二面是两个事项；"一面改期"只改一面，不会改到更晚的二面上；岗位步骤按时间排、不补没收到的阶段。"""
    rec = future(-1)
    a, b2 = future(3, 10), future(5, 15)
    co = dict(company="云岫科技", position="算法工程师", stage="面试", job_type="校招")
    n1 = feed(db, ext(**co, round="一面", start_at=T(month=a.month, day=a.day, hour=10, minute=0)), rec)
    n2 = feed(db, ext(**co, round="二面", start_at=T(month=b2.month, day=b2.day, hour=15, minute=0)), rec + dt.timedelta(hours=1))
    assert n1.event_id != n2.event_id
    e1, e2 = db.get(Event, n1.event_id), db.get(Event, n2.event_id)
    assert (e1.round, e2.round) == ("一面", "二面")
    a2 = future(4, 9)
    n3 = feed(db, ext(**{**co, "round": "一 面"}, notice_type="改期", start_at=T(month=a2.month, day=a2.day, hour=9, minute=0)),
              rec + dt.timedelta(hours=2))
    db.refresh(e1)
    db.refresh(e2)
    assert n3.event_id == e1.id and e1.start_at == a2 and e1.previous_start == a and e2.start_at == b2

    from app import api
    j = db.get(Job, e1.job_id)
    steps = api._steps(j, db)
    assert [x["label"] for x in steps] == ["一面", "二面"]
    assert steps[0]["previous_start"] is not None


def test_conflict_detected(db):
    rec = future(-1)
    t = future(5, 15)
    feed(db, ext(company="甲公司", position="算法", stage="笔试", start_at=T(month=t.month, day=t.day, hour=15)), rec)
    feed(db, ext(company="乙公司", position="产品", stage="面试", start_at=T(month=t.month, day=t.day, hour=16)), rec)
    conf = pipeline.find_conflicts(db, 1)
    assert len(conf) == 1 and conf[0]["kind"] == "clash"  # 笔试按 2 小时估算，与 16 点面试重叠
    assert db.query(Reminder).filter(Reminder.kind.like("conflict:%")).count() == 1


def test_missing_date_goes_to_review(db):
    n = feed(db, ext(company="丙公司", stage="面试", start_at=T("上午10点", hour=10), confidence="低"), future(-1))
    assert n.state == "review"
    assert "时间有疑点" in n.review_reasons


def test_missing_company_goes_to_review_then_resolved(db):
    t = future(2, 10)
    n = feed(db, ext(stage="面试", start_at=T(month=t.month, day=t.day, hour=10)), future(-1))
    assert n.state == "review" and n.job_id is None
    pipeline.resolve_review(db, n, company="丁公司")
    db.refresh(n)
    assert n.state == "done" and n.event_id is not None


def test_duplicate_notice_merges(db):
    rec = future(-1)
    t = future(6, 9)
    a = feed(db, ext(company="戊公司", stage="测评", start_at=T(month=t.month, day=t.day, hour=9)), rec)
    b = feed(db, ext(company="戊公司", stage="测评", notice_type="提醒", start_at=T(month=t.month, day=t.day, hour=9),
                     location="线上"), rec + dt.timedelta(days=1))
    assert a.event_id == b.event_id
    assert db.get(Event, a.event_id).location == "线上"


def test_mode_mutes_other_type(db):
    u = db.get(User, 1)
    u.mode = "campus"
    db.commit()
    t = future(3, 10)
    n = feed(db, ext(company="己公司", position="暑期实习", stage="面试", job_type="实习",
                     start_at=T(month=t.month, day=t.day, hour=10)), future(-1))
    states = {r.state for r in db.query(Reminder).filter_by(event_id=n.event_id)}
    assert states == {"muted"}


def test_dispatch_marks_due(db):
    t = future(1, 10)
    feed(db, ext(company="庚公司", stage="面试", start_at=T(month=t.month, day=t.day, hour=10)), future(-1))
    db.get(User, 1).email_reminder = False
    db.commit()
    n = reminders.dispatch(db)
    assert n >= 1  # 至少"新通知"那条立即到点
    assert db.query(Reminder).filter_by(state="due").count() >= 1


def test_norm():
    assert pipeline.norm("星河科技（中国）有限公司") == pipeline.norm("星河科技")
    assert pipeline.norm_position("后端开发 岗") == pipeline.norm_position("后端开发")


def test_time_range_end_inherits_date(db):
    t = future(2, 14)
    n = feed(db, ext(company="辛公司", stage="面试", start_at=T(month=t.month, day=t.day, hour=14),
                     end_at=T("14:00-15:00", hour=15, minute=0)), future(-1))
    ev = db.get(Event, n.event_id)
    assert ev.end_at == t.replace(hour=15)
    assert "end_at" not in (ev.flags or {})


def test_latest_entry_far_from_start_dropped(db):
    t = future(3, 19)
    n = feed(db, ext(company="壬公司", stage="笔试", start_at=T(month=t.month, day=t.day, hour=19),
                     latest_entry_at=T("开考15分钟后不得进入", rel_amount=15, rel_unit="小时")), future(-1))
    ev = db.get(Event, n.event_id)
    assert ev.latest_entry_at is None


def test_llm_match_and_alias(db, monkeypatch):
    """规则归不上 → 大模型判为已有岗位 → 沉淀别名；下一条同写法直接命中，不再调用大模型。"""
    from app import llm as _llm
    t0 = dt.datetime(2026, 12, 1, 10, 0, tzinfo=TZ)
    feed(db, ext(company="字节跳动", position="后端开发", stage="笔试", start_at=T(month=12, day=10, hour=19)), t0)
    jid = db.query(Job).one().id
    calls = []

    def fake(company, position, stage, subject, jobs):
        calls.append(company)
        return {"decision": "existing", "job_id": jid, "reason": "中英文名"}
    monkeypatch.setattr(_llm, "match_job", fake)
    feed(db, ext(company="ByteDance", position="Backend Engineer", stage="面试", start_at=T(month=12, day=15, hour=10)), t0)
    feed(db, ext(company="ByteDance", position="Backend Engineer", stage="面试", start_at=T(month=12, day=16, hour=10)), t0)
    assert db.query(Job).count() == 1 and len(calls) == 1


def test_llm_unsure_goes_to_review(db, monkeypatch):
    from app import llm as _llm
    t0 = dt.datetime(2026, 12, 1, 10, 0, tzinfo=TZ)
    feed(db, ext(company="星河科技", position="前端", stage="笔试", start_at=T(month=12, day=10, hour=19)), t0)
    monkeypatch.setattr(_llm, "match_job", lambda *a, **k: {"decision": "unsure", "job_id": None, "reason": "拿不准"})
    n = feed(db, ext(company="星河集团", stage="面试", start_at=T(month=12, day=12, hour=10)), t0)
    assert n.state == "review" and "岗位归属不确定" in n.review_reasons and db.query(Job).count() == 1


def test_silence_and_brief(db):
    from app.models import Reminder as R
    old = now_() - dt.timedelta(days=12)
    feed(db, ext(company="远山科技", position="测试", stage="笔试", start_at=T(month=old.month, day=old.day, hour=9)), old)
    assert reminders.silence_check(db) == 1 and reminders.silence_check(db) == 0  # 同一环节只提醒一次
    title, body = reminders.brief_text(db, db.query(User).first())
    assert "今日简报" in title and body


def now_():
    return dt.datetime.now(TZ)


def test_unexpected_error_marks_failed_and_retry_window(db, monkeypatch):
    """处理中出现非大模型的意外异常：标为失败并记录原因；刚到的通知不被定时重试抢先处理。"""
    from app.models import now as _now
    def boom(_n):
        raise RuntimeError("意外")
    monkeypatch.setattr(pipeline.llm, "extract", boom)
    n = Notice(user_id=1, source="share", subject="x", body="正文", received_at=_now(), trace_id="t")
    db.add(n)
    db.commit()
    pipeline.process(db, n)
    db.refresh(n)
    assert n.state == "failed" and "RuntimeError" in n.relevance_reason
    fresh = Notice(user_id=1, source="share", subject="y", body="正文", received_at=_now(), trace_id="t")
    db.add(fresh)
    db.commit()
    ids = {x.id for x in pipeline.pending_retry(db)}
    assert n.id in ids and fresh.id not in ids
