"""待核实的完整交互与去确认卡：候选岗位及依据、时间推算依据与备选、一键决定、拟好的确认回复。"""

from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from app import llm, pipeline, security
from app.main import app
from app.models import Alias, Card, Event, Job, Notice, Reminder, SentMail, SessionLocal, User
from tests.test_flow import TZ, T, db, ext, feed  # noqa: F401  复用工作流测试的夹具与构造函数


def _client():
    c = TestClient(app, base_url="https://t")
    tok = c.post("/api/v1/auth/login", json={"username": "tt", "password": "123456"}).json()["token"]
    return c, {"Authorization": f"Bearer {tok}"}


def _user(db, sign="王同学"):
    u = db.query(User).first()
    u.username, u.pw_hash, u.sign_name = "tt", security.hash_password("123456"), sign
    db.commit()
    return u


def test_unsure_job_candidates_and_one_click(db, monkeypatch):
    _user(db)
    t0 = dt.datetime(2026, 12, 1, 10, 0, tzinfo=TZ)
    feed(db, ext(company="星河科技", position="前端开发", stage="笔试", start_at=T(month=12, day=10, hour=19)), t0,
         sender="HR <hr@xinghe-sim.cn>")
    feed(db, ext(company="远山科技", position="测试", stage="笔试", start_at=T(month=12, day=11, hour=19)), t0)
    j1 = db.query(Job).filter(Job.company == "星河科技").one()
    monkeypatch.setattr(llm, "match_job", lambda *a, **k: {"decision": "unsure", "job_id": j1.id, "reason": "简称可能是同一家"})
    n = feed(db, ext(company="星河集团", position="前端", stage="面试", start_at=T(month=12, day=14, hour=10)), t0,
             sender="招聘 <campus@xinghe-sim.cn>")
    assert n.state == "review" and n.review_hint["job_id"] == j1.id

    c, h = _client()
    r = c.get("/api/v1/review", headers=h).json()[0]
    assert r["need_job"] and r["suggested_job_id"] == j1.id
    top = r["candidates"][0]
    assert top["id"] == j1.id
    why = "；".join(top["why"])
    assert "大模型倾向" in why and "发件域名 xinghe-sim.cn" in why and "岗位名相近" in why
    assert r["new_job"] == {"company": "星河集团", "position": "前端"}
    assert any(x["key"] == "岗位归属不确定" and "拿不准" in x["text"] for x in r["reasons"])

    # 一键归入：建事项、沉淀别名，之后同样写法直接命中
    assert c.post(f"/api/v1/review/{n.id}", json={}, headers=h).status_code == 400  # 没选岗位不能"没问题"
    d = c.post(f"/api/v1/review/{n.id}", json={"job_id": j1.id}, headers=h).json()
    assert d["job_id"] == j1.id and d["event_id"]
    db.expire_all()
    assert db.get(Notice, n.id).state == "done" and db.get(Notice, n.id).review_hint is None
    assert db.query(Alias).filter(Alias.job_id == j1.id, Alias.by == "student").count() == 1
    assert c.post(f"/api/v1/review/{n.id}", json={"job_id": j1.id}, headers=h).status_code == 409


def test_unsure_new_job(db, monkeypatch):
    _user(db)
    t0 = dt.datetime(2026, 12, 1, 10, 0, tzinfo=TZ)
    feed(db, ext(company="星河科技", stage="笔试", start_at=T(month=12, day=10, hour=19)), t0)
    monkeypatch.setattr(llm, "match_job", lambda *a, **k: {"decision": "unsure", "job_id": None, "reason": "拿不准"})
    n = feed(db, ext(company="星河银行", stage="面试", start_at=T(month=12, day=12, hour=10)), t0)
    c, h = _client()
    c.post(f"/api/v1/review/{n.id}", json={"new_job": True}, headers=h)
    db.expire_all()
    assert db.query(Job).count() == 2
    assert db.query(Alias).join(Job, Alias.job_id == Job.id).filter(Job.company.like("星河%")).count() == 0
    assert db.get(Event, db.get(Notice, n.id).event_id).job.company == "星河银行"


def test_weekday_mismatch_alternatives(db):
    _user(db)
    t0 = dt.datetime(2026, 12, 5, 10, 0, tzinfo=TZ)  # 周六
    n = feed(db, ext(company="青禾智能", stage="面试",
                     start_at=T("12月10日（周五）14:00", month=12, day=10, weekday=5, hour=14)), t0)
    assert n.state == "review"
    c, h = _client()
    r = c.get("/api/v1/review", headers=h).json()[0]
    assert not r["need_job"] and r["current_job"]["company"] == "青禾智能"
    t = r["times"][0]
    assert t["field"] == "start_at" and "日期和星期几对不上" in t["basis"] and "12月10日（周四）" in t["basis"]
    vals = [a["value"] for a in t["alternatives"]]
    assert vals[:2] == ["2026-12-10T14:00", "2026-12-11T14:00"]
    c.post(f"/api/v1/review/{n.id}", json={"times": {"start_at": "2026-12-11T14:00"}}, headers=h)
    db.expire_all()
    ev = db.get(Event, db.get(Notice, n.id).event_id)
    assert ev.start_at.astimezone(TZ).day == 11 and "start_at" not in (ev.flags or {}) and ev.confidence == "高"


def test_missing_date_alternatives(db):
    _user(db)
    t0 = dt.datetime(2026, 12, 5, 9, 0, tzinfo=TZ)
    n = feed(db, ext(company="澄岚科技", stage="面试", start_at=T("上午10点二面", hour=10)), t0)
    assert n.state == "review" and n.event_id is None
    c, h = _client()
    t = c.get("/api/v1/review", headers=h).json()[0]["times"][0]
    assert t["required"] and t["guess"] is None and "没写哪一天" in t["basis"]
    labels = [a["label"] for a in t["alternatives"]]
    assert labels[0].startswith("今天") and labels[1].startswith("明天")
    c.post(f"/api/v1/review/{n.id}", json={"times": {"start_at": t["alternatives"][1]["value"]}}, headers=h)
    db.expire_all()
    ev = db.get(Event, db.get(Notice, n.id).event_id)
    assert ev.start_at.astimezone(TZ) == dt.datetime(2026, 12, 6, 10, 0, tzinfo=TZ)


def test_confirm_reply_card(db):
    u = _user(db, sign=None)
    now = dt.datetime.now(TZ)
    s = now + dt.timedelta(days=4)
    dl = now + dt.timedelta(days=2)
    n = feed(db, ext(company="澄岚科技", position="后端", stage="面试", start_at=T(month=s.month, day=s.day, hour=15),
                     confirm_method="回复邮件", confirm_deadline=T(month=dl.month, day=dl.day, hour=18)),
             now - dt.timedelta(hours=1), source="email", sender="HR <hr@chenglan-sim.cn>", subject="面试邀请")
    eid = n.event_id
    c, h = _client()
    d = c.get(f"/api/v1/events/{eid}", headers=h).json()["confirm_draft"]
    assert d["to"] == "hr@chenglan-sim.cn" and d["subject"] == "Re: 面试邀请" and "确认参加" in d["body"]
    assert d["missing"]  # 没填署名：提示补上
    u.sign_name = "王同学"
    db.commit()
    d = c.get(f"/api/v1/events/{eid}", headers=h).json()["confirm_draft"]
    assert not d["missing"] and "王同学" in d["body"]
    card = c.post(f"/api/v1/events/{eid}/confirm-reply", json={}, headers=h).json()
    assert card["kind"] == "send_email" and card["payload"]["purpose"] == "confirm" and card["state"] == "pending"
    card2 = c.post(f"/api/v1/events/{eid}/confirm-reply", json={"body": d["body"] + "\n谢谢"}, headers=h).json()
    db.expire_all()
    assert db.get(Card, card["id"]).state == "rejected"  # 旧卡片被替代，不会两张都能发
    r = c.post(f"/api/v1/cards/{card2['id']}/approve", json={}, headers=h).json()
    assert r["sent"] and r["simulated"]
    e = c.get(f"/api/v1/events/{eid}", headers=h).json()
    assert e["confirmed"] and e["confirm_draft"] is None
    assert c.post(f"/api/v1/events/{eid}/confirm-reply", json={}, headers=h).status_code == 409
    db.expire_all()
    assert db.query(SentMail).filter(SentMail.card_id == card2["id"]).count() == 1
    db.query(SentMail).delete()
    db.query(Card).delete()
    db.query(Reminder).delete()
    db.commit()


def test_validation_messages_in_chinese(db):
    _user(db)
    c, h = _client()
    r = c.post("/api/v1/notices/import", json={"text": ""}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "BAD_INPUT" and "内容太短" in r.json()["message"]
    r = c.patch("/api/v1/me", json={"brief_hour": 99}, headers=h)
    assert "简报时间超出范围" in r.json()["message"]
    n = feed(db, ext(company="甲", stage="面试", start_at=T(month=12, day=20, hour=10)), dt.datetime.now(TZ))
    r = c.post(f"/api/v1/events/{n.event_id}/page", json={"url": "javascript:alert(1)", "text": "页面文字"}, headers=h)
    assert r.status_code == 422 and "链接" in r.json()["message"]
