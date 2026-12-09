"""账号：邮箱验证码注册、登录（含早期用户名账号）、失败锁定、找回与修改密码、退出、多邮箱时的发信邮箱。"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app import accounts, mailer, security
from app.main import app
from app.models import EmailCode, Mailbox, Notice, SessionLocal, Token, User, init_db, now

C = TestClient(app, base_url="https://t")
API = "/api/v1"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    init_db()
    monkeypatch.setenv("YY_AUTH_DEV", "1")
    accounts._fails.clear()
    with SessionLocal() as s:
        for t in (EmailCode, Token, Mailbox, User):
            s.query(t).delete()
        s.commit()


def code(email, purpose="register"):
    r = C.post(f"{API}/auth/code", json={"email": email, "purpose": purpose})
    assert r.status_code == 200, r.text
    return r.json()["dev_code"]


def test_register_with_email_code():
    c = code("Stu@QQ.com")
    r = C.post(f"{API}/auth/register", json={"email": "stu@qq.com", "code": "000000" if c != "000000" else "111111", "password": "abc123"})
    assert r.status_code == 400 and "还可以再试 4 次" in r.json()["message"]
    r = C.post(f"{API}/auth/register", json={"email": "stu@qq.com", "code": c, "password": "abc123"}).json()
    assert r["user"]["email"] == "stu@qq.com" and r["user"]["login_mailbox_bound"] is False and r["token"]
    # 已注册：不能再发注册验证码；验证码用过即失效
    assert C.post(f"{API}/auth/code", json={"email": "stu@qq.com", "purpose": "register"}).status_code == 409
    assert C.post(f"{API}/auth/register", json={"email": "x2@qq.com", "code": c, "password": "abc123"}).status_code == 400


def test_code_cooldown_and_tries():
    code("a@qq.com")
    r = C.post(f"{API}/auth/code", json={"email": "a@qq.com", "purpose": "register"})
    assert r.status_code == 429 and "秒后再试" in r.json()["message"]
    with SessionLocal() as s:
        s.query(EmailCode).update({"created_at": now() - dt.timedelta(minutes=2)})
        s.commit()
    c = code("a@qq.com")
    for _ in range(5):
        C.post(f"{API}/auth/register", json={"email": "a@qq.com", "code": "999999" if c != "999999" else "888888", "password": "abc123"})
    r = C.post(f"{API}/auth/register", json={"email": "a@qq.com", "code": c, "password": "abc123"})
    assert r.status_code == 400 and "重新获取" in r.json()["message"]  # 错 5 次后正确的也不再接受


def test_code_needs_sender_when_not_dev(monkeypatch):
    monkeypatch.setenv("YY_AUTH_DEV", "0")
    monkeypatch.setattr(accounts, "_sender", lambda: None)
    r = C.post(f"{API}/auth/code", json={"email": "b@qq.com", "purpose": "register"})
    assert r.status_code == 503 and "dev_code" not in r.text


def test_login_email_legacy_and_lock():
    with SessionLocal() as s:
        s.add(User(username="olduser", pw_hash=security.hash_password("abc123")))
        s.add(User(username="n@qq.com", email="n@qq.com", pw_hash=security.hash_password("abc123")))
        s.commit()
    assert C.post(f"{API}/auth/login", json={"username": "olduser", "password": "abc123"}).status_code == 200  # 旧版 App
    assert C.post(f"{API}/auth/login", json={"account": "N@QQ.com ", "password": "abc123"}).status_code == 200
    for _ in range(5):
        assert C.post(f"{API}/auth/login", json={"account": "n@qq.com", "password": "wrong1"}).status_code == 401
    r = C.post(f"{API}/auth/login", json={"account": "n@qq.com", "password": "abc123"})
    assert r.status_code == 429 and "分钟后再试" in r.json()["message"]


def test_reset_change_password_and_logout():
    with SessionLocal() as s:
        s.add(User(username="r@qq.com", email="r@qq.com", pw_hash=security.hash_password("abc123")))
        s.commit()
    t1 = C.post(f"{API}/auth/login", json={"account": "r@qq.com", "password": "abc123"}).json()["token"]
    assert C.post(f"{API}/auth/code", json={"email": "nobody@qq.com", "purpose": "reset"}).status_code == 404
    c = code("r@qq.com", "reset")
    t2 = C.post(f"{API}/auth/reset", json={"email": "r@qq.com", "code": c, "password": "new123"}).json()["token"]
    assert C.get(f"{API}/me", headers={"Authorization": f"Bearer {t1}"}).status_code == 401  # 旧登录失效
    h2 = {"Authorization": f"Bearer {t2}"}
    t3 = C.post(f"{API}/auth/login", json={"account": "r@qq.com", "password": "new123"}).json()["token"]
    assert C.post(f"{API}/auth/password", json={"old_password": "bad", "new_password": "abc999"}, headers=h2).status_code == 400
    assert C.post(f"{API}/auth/password", json={"old_password": "new123", "new_password": "abc999"}, headers=h2).status_code == 200
    assert C.get(f"{API}/me", headers=h2).status_code == 200  # 当前设备保持登录
    assert C.get(f"{API}/me", headers={"Authorization": f"Bearer {t3}"}).status_code == 401  # 其他设备失效
    C.post(f"{API}/auth/logout", headers=h2)
    assert C.get(f"{API}/me", headers=h2).status_code == 401


def test_token_expiry():
    with SessionLocal() as s:
        s.add(User(username="e@qq.com", email="e@qq.com", pw_hash=security.hash_password("abc123")))
        s.commit()
    t = C.post(f"{API}/auth/login", json={"account": "e@qq.com", "password": "abc123"}).json()["token"]
    with SessionLocal() as s:
        s.query(Token).update({"created_at": now() - dt.timedelta(days=91)})
        s.commit()
    assert C.get(f"{API}/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_login_mailbox_flag_and_sending_mailbox():
    with SessionLocal() as s:
        u = User(username="m@qq.com", email="m@qq.com", pw_hash=security.hash_password("abc123"))
        s.add(u)
        s.flush()
        kw = dict(imap_host="imap.x", smtp_host="smtp.x", secret="x", consent_at=now(), consent_version="v")
        other = Mailbox(user_id=u.id, address="m2@163.com", **kw)
        s.add(other)
        s.commit()
        t = C.post(f"{API}/auth/login", json={"account": "m@qq.com", "password": "abc123"}).json()
        assert t["user"]["login_mailbox_bound"] is False and t["user"]["mailbox_count"] == 1
        login_mb = Mailbox(user_id=u.id, address="m@qq.com", **kw)
        s.add(login_mb)
        s.commit()
        me = C.get(f"{API}/me", headers={"Authorization": f"Bearer {t['token']}"}).json()
        assert me["login_mailbox_bound"] is True and me["mailbox_count"] == 2
        n = Notice(user_id=u.id, mailbox_id=other.id, source="email", subject="s", body="b", received_at=now(),
                   trace_id="t", message_id="<x@163>")
        s.add(n)
        s.commit()
        assert mailer.sending_mailbox(s, u, "<x@163>", None).id == other.id  # 从收到通知的邮箱回复
        assert mailer.sending_mailbox(s, u, None, None).id == login_mb.id  # 否则用登录邮箱


def test_stats_and_job_span():
    from app.models import Job
    c = code("st@qq.com")
    tok = C.post(f"{API}/auth/register", json={"email": "st@qq.com", "code": c, "password": "abc123"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    with SessionLocal() as s:
        uid = s.query(User).filter_by(email="st@qq.com").one().id
        j = Job(user_id=uid, company="星图-sim科技", norm_key="k")
        s.add(j)
        s.flush()
        cur = now()
        for i, st in enumerate(("done", "review", "irrelevant", "done")):
            s.add(Notice(user_id=uid, source="share", received_at=cur - dt.timedelta(days=i), state=st,
                         trace_id="t", job_id=j.id if st == "done" else None))
        s.add(Notice(user_id=uid, source="share", received_at=cur - dt.timedelta(days=30), state="done", trace_id="t"))
        s.commit()
    r = C.get(f"{API}/stats", headers=h).json()
    assert len(r["counts"]) == 14 and r["total"] == 3 and r["skipped"] == 1 and r["counts"][-1] == 1
    jobs = C.get(f"{API}/jobs", headers=h).json()
    assert jobs[0]["first_at"] is not None and jobs[0]["last_at"] is None
    # 只收到过面试通知的岗位：经历过的阶段只有面试，不补网申、笔试
    from app.models import Event
    with SessionLocal() as s:
        j2 = Job(user_id=uid, company="云帆-sim", norm_key="k2", stage="面试")
        s.add(j2)
        s.flush()
        s.add(Event(user_id=uid, job_id=j2.id, stage="面试", start_at=now() + dt.timedelta(days=2)))
        s.commit()
    jobs = {x["company"]: x for x in C.get(f"{API}/jobs", headers=h).json()}
    assert jobs["云帆-sim"]["stages"] == ["面试"]
