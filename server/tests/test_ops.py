"""运维相关：管理端登录防护与会话失效、告警开关闭、每日运维摘要、线上版本显示。"""

from __future__ import annotations

import datetime as dt
import os

os.environ["ADMIN_TOKEN"] = "test-admin-token"

from fastapi.testclient import TestClient  # noqa: E402

from app import admin, alerts, config  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (Alert, LlmCall, Mailbox, Notice, OpsDigest, Reminder, SessionLocal, User,  # noqa: E402
                        init_db, now)

TOKEN = "test-admin-token"


def _client() -> TestClient:
    return TestClient(app, base_url="https://testserver")


def _reset():
    init_db()
    with SessionLocal() as s:
        for t in (Alert, OpsDigest, LlmCall, Reminder, Notice, Mailbox, User):
            s.query(t).delete()
        s.commit()
    admin._fails.clear()
    admin._locked_until.clear()
    admin._sessions.clear()


def _mailbox(s, u, **kw) -> Mailbox:
    m = Mailbox(user_id=u.id, address="student@example.com", secret="x", imap_host="h", smtp_host="h",
                consent_at=now(), consent_version="v", **kw)
    s.add(m)
    s.commit()
    return m


# ---------- 登录防护 ----------

def test_login_lockout_after_failures():
    _reset()
    with _client() as c:
        for _ in range(admin.PER_IP_MAX):
            c.post("/admin/login", data={"token": "wrong"})
        r = c.post("/admin/login", data={"token": TOKEN}, follow_redirects=False)
        assert "/admin/login?err=" in r.headers["location"]  # 锁定期间口令对了也不放行
        assert c.get("/admin", follow_redirects=False).status_code == 303
        admin._locked_until.clear()
        r = c.post("/admin/login", data={"token": TOKEN}, follow_redirects=False)
        assert r.headers["location"] == "/admin"


def test_global_lock_across_sources():
    _reset()
    for i in range(admin.GLOBAL_MAX):
        admin._record_fail(f"10.0.0.{i}")  # 换着来源猜也会触发整体锁定
    assert admin._lock_left("10.9.9.9") > 0


def test_logout_invalidates_session():
    _reset()
    with _client() as c:
        c.post("/admin/login", data={"token": TOKEN})
        sid = c.cookies.get(admin.COOKIE)
        assert sid and "运行概览" in c.get("/admin").text
        c.get("/admin/logout")
    with _client() as c2:  # 退出后，旧的会话凭据不能再用
        c2.cookies.set(admin.COOKIE, sid)
        assert c2.get("/admin", follow_redirects=False).status_code == 303


def test_session_expires(monkeypatch):
    _reset()
    with _client() as c:
        c.post("/admin/login", data={"token": TOKEN})
        t = admin.time.time()
        monkeypatch.setattr(admin.time, "time", lambda: t + admin.SESSION_TTL + 1)
        assert c.get("/admin", follow_redirects=False).status_code == 303


# ---------- 告警 ----------

def test_alert_mailbox_auth_open_dedupe_resolve():
    _reset()
    with SessionLocal() as s:
        u = User(username="real", pw_hash="x")
        s.add(u)
        s.commit()
        m = _mailbox(s, u, state="error", last_error="登录被拒，授权码可能已失效",
                     last_sync_at=now() - dt.timedelta(minutes=alerts.MAILBOX_AUTH_MIN + 5))
        new = alerts.check(s)
        assert [a.kind for a in new] == ["mailbox_auth"]
        assert "student@example.com" not in new[0].message  # 地址脱敏
        assert alerts.check(s) == []  # 未恢复前不重复开
        assert s.query(Alert).count() == 1
        m.state, m.last_error = "ok", None
        s.commit()
        alerts.check(s)
        assert s.query(Alert).one().resolved_at is not None


def test_alert_mailbox_short_outage_ignored():
    _reset()
    with SessionLocal() as s:
        u = User(username="real", pw_hash="x")
        s.add(u)
        s.commit()
        _mailbox(s, u, state="error", last_error="连接中断，正在重试", last_sync_at=now() - dt.timedelta(minutes=10))
        assert alerts.check(s) == []


def test_alert_llm_failure_rate_and_reminders():
    _reset()
    cur = now()
    with SessionLocal() as s:
        u = User(username="real", pw_hash="x")
        s.add(u)
        s.commit()
        s.add_all([LlmCall(at=cur, purpose="extract", ok=i >= 3, ms=100, error=None if i >= 3 else "Timeout")
                   for i in range(6)])
        s.add(Reminder(user_id=u.id, kind="before_1h", level="event", title="t", body="b",
                       due_at=cur - dt.timedelta(minutes=10)))  # 过点未触发
        s.add(Reminder(user_id=u.id, kind="before_1h", level="urgent", title="t", body="b", state="due",
                       due_at=cur - dt.timedelta(minutes=3), fired_at=cur - dt.timedelta(minutes=3)))  # 邮件没发出
        s.commit()
        kinds = {a.kind for a in alerts.check(s)}
        assert {"llm_fail", "reminder_stuck", "reminder_email"} <= kinds


def test_digest_and_admin_pages(monkeypatch):
    _reset()
    monkeypatch.setattr(config, "revision", lambda: "abc1234 20261207-190200")
    with SessionLocal() as s:
        u = User(username="real", pw_hash="x")
        s.add(u)
        s.commit()
        s.add(Notice(user_id=u.id, source="share", subject="真实学生的秘密主题", body="真实正文", trace_id="t1",
                     received_at=now(), state="done"))
        _mailbox(s, u, state="error", last_error="登录被拒，授权码可能已失效",
                 last_sync_at=now() - dt.timedelta(hours=1))
        cur = now()
        s.add_all([Reminder(user_id=u.id, kind="eve", level="event", title="t", body="b", state="delivered",
                            due_at=cur - dt.timedelta(hours=2), fired_at=cur - dt.timedelta(hours=2),
                            delivered_at=cur - dt.timedelta(hours=1)),
                   Reminder(user_id=u.id, kind="eve", level="event", title="t", body="b", state="cancelled",
                            due_at=cur - dt.timedelta(hours=2))])  # 已取消的不算应到点
        s.commit()
        alerts.check(s)
        d = alerts.daily_digest(s)
        assert "应到点 1、已触发 1" in d.text
        assert "abc1234" in d.text and "邮箱登录被拒" in d.text and "【通知】新到 1" in d.text
        assert "真实学生的秘密主题" not in d.text and "真实正文" not in d.text
    with _client() as c:
        c.post("/admin/login", data={"token": TOKEN})
        home = c.get("/admin").text
        assert "abc1234" in home and "未恢复的告警 1 项" in home
        page = c.get("/admin/alerts").text
        assert "邮箱登录被拒" in page and "应约运维摘要" in page
        r = c.post("/admin/alerts/run", data={"op": "digest"}, follow_redirects=False)
        assert r.status_code == 303
    with SessionLocal() as s:
        assert s.query(OpsDigest).count() == 2
