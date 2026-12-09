"""管理端与测试工具：登录保护、隐私边界、剧本注入（假的大模型输出）。"""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("YY_DATA_DIR", tempfile.mkdtemp(prefix="yy-test-"))
os.environ["YY_MAIL_SYNC"] = "0"
os.environ["ADMIN_TOKEN"] = "test-admin-token"

from fastapi.testclient import TestClient  # noqa: E402

from app import llm, testkit  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Event, Job, Notice, Reminder, SessionLocal, User, init_db, now  # noqa: E402
from app.schema import Relevance  # noqa: E402


def _client() -> TestClient:
    c = TestClient(app, base_url="https://testserver")
    return c


def _reset():
    init_db()
    with SessionLocal() as s:
        for t in (Reminder, Notice, Event, Job, User):
            s.query(t).delete()
        s.commit()


def test_login_required_and_privacy(monkeypatch):
    _reset()
    with _client() as c:
        r = c.get("/admin", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("/admin/login")
        assert c.post("/admin/login", data={"token": "wrong"}, follow_redirects=False).headers["location"].startswith("/admin/login")
        c.post("/admin/login", data={"token": "test-admin-token"})
        assert "运行概览" in c.get("/admin").text
        with SessionLocal() as s:
            real = User(username="real", pw_hash="x")
            s.add(real)
            s.commit()
            n = Notice(user_id=real.id, source="share", subject="真实学生的秘密主题", body="真实正文", trace_id="abc123", received_at=now(),
                       state="irrelevant", relevance_by="rule:marketing")
            s.add(n)
            s.commit()
            nid, rid = n.id, real.id
        assert "真实学生的秘密主题" not in c.get("/admin/notices").text
        page = c.get(f"/admin/notices/{nid}").text
        assert "真实学生的秘密主题" not in page and "真实正文" not in page
        # 非测试账号不能被投放
        r = c.post("/admin/test/send", data={"uid": str(rid), "sc": "main", "steps": "1", "mode": "inject"},
                   follow_redirects=False)
        assert "msg=" in r.headers["location"]
        with SessionLocal() as s:
            assert s.query(Notice).filter(Notice.user_id == rid).count() == 1


def test_inject_irrelevant_step(monkeypatch):
    """注入"为你推荐"那一步：规则或大模型判无关后正文丢弃，核对通过。"""
    _reset()
    monkeypatch.setattr(llm, "judge_relevance", lambda n: Relevance(relevant=False, reason="推荐"))
    with SessionLocal() as s:
        u = User(username="tester", pw_hash="x", is_test=True)
        s.add(u)
        s.commit()
        sc = testkit.scenario("main")
        st = sc.steps[-1]
        base = testkit.day(0)
        n = testkit.inject(s, u, st, base)
        assert n.demo and n.state == "irrelevant"
        checks = st.checks(s, u.id, base)
        assert checks and all(c.ok for c in checks), checks
        testkit.reset_user(s, u)
        assert s.query(Notice).filter(Notice.user_id == u.id).count() == 0


def test_custom_requires_sim_sender():
    _reset()
    with SessionLocal() as s:
        u = User(username="tester2", pw_hash="x", is_test=True)
        s.add(u)
        s.commit()
        uid = u.id
    with _client() as c:
        c.post("/admin/login", data={"token": "test-admin-token"})
        r = c.post("/admin/test/custom", data={"uid": str(uid), "sender": "hr@realcompany.com", "subject": "x", "body": "y",
                                               "mode": "inject"}, follow_redirects=False)
        assert "msg=" in r.headers["location"]
        assert "测试管理" in c.get(f"/admin/test?user={uid}").text


def test_maintenance(tmp_path, monkeypatch):
    import datetime as dt
    from app import maintenance
    from app.models import LlmCall, Mailbox
    _reset()
    monkeypatch.setattr(maintenance, "BACKUP_DIR", tmp_path / "bak")
    with SessionLocal() as s:
        u = User(username="m", pw_hash="x")
        s.add(u)
        s.commit()
        old, new = now() - dt.timedelta(days=200), now() - dt.timedelta(days=10)
        s.add_all([Notice(user_id=u.id, source="share", body="旧原文", received_at=old, trace_id="o", state="done",
                          extraction={"company": "甲"}),
                   Notice(user_id=u.id, source="share", body="新原文", received_at=new, trace_id="n", state="done"),
                   LlmCall(at=old, purpose="extract", ok=True, ms=1, attempts=1),
                   Mailbox(user_id=u.id, address="a@b-sim.com", secret="x", imap_host="h", smtp_host="h", consent_at=now(), consent_version="v")])
        s.commit()
    c = maintenance.cleanup()
    assert c == {"bodies": 1, "llm_calls": 1}
    with SessionLocal() as s:
        bodies = {n.trace_id: (n.body, n.extraction) for n in s.query(Notice)}
        assert bodies["o"] == (None, {"company": "甲"}) and bodies["n"][0] == "新原文"
        mid = s.query(Mailbox).first().id
    for _ in range(9):
        maintenance.backup()
    assert len(maintenance.list_backups()) <= maintenance.KEEP_BACKUPS
    assert maintenance.sizes()["tables"]["notices"] == 2
    with _client() as cl:
        cl.post("/admin/login", data={"token": "test-admin-token"})
        assert "各表行数" in cl.get("/admin/maint").text
        cl.post("/admin/maint/mailbox", data={"mid": str(mid), "op": "pause"})
        with SessionLocal() as s:
            assert s.get(Mailbox, mid).state == "paused"
        cl.post("/admin/maint/mailbox", data={"mid": str(mid), "op": "resume"})
        with SessionLocal() as s:
            assert s.get(Mailbox, mid).state == "ok"


def test_company_scripts_preview_send_and_batch(monkeypatch):
    """公司剧本：列表、看正文、单封注入、定时排队投放（公司之间轮流、跳过已投放的）。"""
    import time
    from app import admin, companies

    _reset()
    monkeypatch.setattr(testkit.pipeline, "process", lambda db, n: setattr(n, "state", "done") or db.commit())
    monkeypatch.setattr(admin, "MIN_EVERY", 0)
    assert len(companies.COMPANIES) == 30
    lens = {len(c.steps) for c in companies.COMPANIES}
    assert min(lens) == 1 and max(lens) >= 6
    # 岗位类型的写法：写明之前的来信不出现"实习""校招""届"等字样，写明之后出现
    import datetime as _dt
    hint = ("实习", "校园招聘", "校招", "届", "管培")
    kinds = {(c.job_type, c.reveal) for c in companies.COMPANIES}
    assert ("未分类", 0) in kinds and any(r > 1 for _, r in kinds)
    for co in companies.COMPANIES:
        for i, st in enumerate(co.steps, 1):
            text = st.subject + st.body(_dt.date(2026, 12, 6))
            clear = bool(co.reveal) and i >= co.reveal
            if not clear:
                assert not any(h in text for h in hint), (co.name, i)
        if co.reveal:
            st = co.steps[co.reveal - 1]
            assert any(h in st.subject + st.body(_dt.date(2026, 12, 6)) for h in hint), (co.name, co.reveal)
    # 同一家公司后面的步骤安排得一定比前面晚（取消、未通过这类不带日期的与上一步同日）
    for co in companies.COMPANIES:
        days = [s.day for s in co.steps]
        assert all(b >= a for a, b in zip(days, days[1:])), (co.name, days)
        dated = [s.day for s in co.steps if s.label not in ("未通过",) and not s.label.endswith("取消")]
        assert len(set(dated)) == len(dated), (co.name, days)
    with SessionLocal() as s:
        u = User(username="tester3", pw_hash="x", is_test=True)
        s.add(u)
        s.commit()
        uid = u.id
    with _client() as c:
        c.post("/admin/login", data={"token": "test-admin-token"})
        page = c.get(f"/admin/test?user={uid}").text
        assert "公司剧本" in page and all(co.name in page for co in companies.COMPANIES)
        pv = c.get(f"/admin/test/mail?user={uid}&c=xingcha&i=3").text
        assert "星槎芯片" in pv and "面试时间" in pv
        r = c.post("/admin/test/company/send", data={"uid": str(uid), "c": "qiwu", "i": "1", "mode": "inject"}, follow_redirects=False)
        assert "%E5%B7%B2%E6%B3%A8%E5%85%A5" in r.headers["location"]  # 已注入
        # 定时投放：栖梧（已投过 1 封，跳过）+ 云杉 2 封 + 远帆 3 封 → 云杉1、远帆1、云杉2、远帆2、远帆3
        c.post("/admin/test/batch", content=f"uid={uid}&c=qiwu&c=yunshan&c=yuanfan&every=0&unit=1&mode=inject&skip=1",
               headers={"Content-Type": "application/x-www-form-urlencoded"})
        order = [(x["c"], x["i"]) for x in admin.BATCH["items"]]
        assert order == [("yunshan", 1), ("yuanfan", 1), ("yunshan", 2), ("yuanfan", 2), ("yuanfan", 3)]
        for _ in range(100):
            if admin.BATCH.get("done"):
                break
            time.sleep(0.1)
        assert admin.BATCH["done"] and all(x["status"] == "已注入" for x in admin.BATCH["items"])
        assert "定时投放已完成" in c.get("/admin/test/batch/status").text
        with SessionLocal() as s:
            assert s.query(Notice).filter(Notice.user_id == uid).count() == 6
        # 全部投过后再选同样的公司：没有可投的
        r = c.post("/admin/test/batch", content=f"uid={uid}&c=qiwu&c=yunshan&every=1&unit=1&mode=inject&skip=1",
                   headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
        assert "msg=" in r.headers["location"]
