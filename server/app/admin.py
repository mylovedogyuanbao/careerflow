"""管理端（网页，/admin）：运行概览、通知处理追踪、测试管理。

隐私边界（02 §2.3.9、§2.4.6）：
- 后台默认只显示统计与元数据；邮件主题、正文、抽取内容只对"测试账号"和演示数据显示；
- 真实学生的通知内容不在后台展示，排查时按追踪编号看处理过程（日志本身不含内容）；
- 测试投放只针对测试账号，邮件投递的收件人只能是该测试账号已绑定的邮箱。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import html
import json
import secrets
import threading
import time
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select

from . import alerts, companies, config, logutil, mailsync, maintenance, security, testkit
from .models import AgentRun, AgentStep, Alert, Card, Event, Job, LlmCall, Mailbox, Notice, OpsDigest, Reminder, SessionLocal, User, now

router = APIRouter(prefix="/admin", include_in_schema=False)
log = logutil.get("admin")
TZ = ZoneInfo("Asia/Shanghai")
COOKIE = "yy_admin"
RUNS: dict[str, dict] = {}  # 测试运行记录（内存，重启即清）
_run_lock = threading.Lock()

e = html.escape
DEMO_TAG = ' <span class="tag amber">演示</span>'


# ---------- 登录 ----------

def _admin_token() -> str | None:
    return config.get("ADMIN_TOKEN")


# 会话存在服务端：退出即失效，12 小时过期；改口令或重启服务后需重新登录
SESSION_TTL = 12 * 3600
_sessions: dict[str, float] = {}  # 会话编号的摘要 → 过期时间
# 防暴力猜口令：同一来源 15 分钟内失败 5 次锁定 15 分钟；所有来源合计失败 20 次则整体锁定 15 分钟
FAIL_WINDOW, LOCK_SECS, PER_IP_MAX, GLOBAL_MAX = 15 * 60, 15 * 60, 5, 20
_fails: dict[str, list[float]] = {}
_locked_until: dict[str, float] = {}
_auth_lock = threading.Lock()


def _sid_key(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()


def _new_session() -> str:
    sid = secrets.token_urlsafe(32)
    t = time.time()
    with _auth_lock:
        for k in [k for k, exp in _sessions.items() if exp < t]:
            del _sessions[k]
        _sessions[_sid_key(sid)] = t + SESSION_TTL
    return sid


def _authed(req: Request) -> bool:
    sid = req.cookies.get(COOKIE, "")
    if not _admin_token() or not sid:
        return False
    with _auth_lock:
        exp = _sessions.get(_sid_key(sid))
    return exp is not None and exp > time.time()


def _client_ip(req: Request) -> str:
    return req.client.host if req.client else "unknown"


def _lock_left(ip: str) -> int:
    """距离解锁还有多少秒；未锁定返回 0。"""
    with _auth_lock:
        until = max(_locked_until.get(ip, 0), _locked_until.get("*", 0))
    return max(0, int(until - time.time()))


def _record_fail(ip: str) -> None:
    t = time.time()
    with _auth_lock:
        for k in (ip, "*"):
            xs = [x for x in _fails.get(k, []) if x > t - FAIL_WINDOW] + [t]
            _fails[k] = xs
            if len(xs) >= (GLOBAL_MAX if k == "*" else PER_IP_MAX):
                _locked_until[k] = t + LOCK_SECS
                _fails[k] = []
                log.error("admin_login_locked", scope="all" if k == "*" else "ip", ip=ip)


def _reset_fails(ip: str) -> None:
    with _auth_lock:
        _fails.pop(ip, None)


async def _form(req: Request) -> dict[str, str]:
    body = (await req.body()).decode()
    return {k: v[0] for k, v in urllib.parse.parse_qs(body, keep_blank_values=True).items()}


@router.get("/login", response_class=HTMLResponse)
def login_page(err: str = ""):
    if not _admin_token():
        return _page("管理端未启用", "<p>请在服务端 <code>.env</code> 中设置 <code>ADMIN_TOKEN</code> 后重启服务。</p>", nav=False)
    msg = f'<p class="bad">{e(err)}</p>' if err else ""
    return _page("登录", f"""{msg}<form method="post" class="card narrow">
      <label>管理口令<input type="password" name="token" autofocus></label><button>登录</button></form>""", nav=False)


@router.post("/login")
async def login(req: Request):
    ip = _client_ip(req)
    if (left := _lock_left(ip)):
        log.warning("admin_login_blocked", ip=ip)
        return RedirectResponse("/admin/login?err=" + urllib.parse.quote(f"尝试次数过多，请 {left // 60 + 1} 分钟后再试"),
                                status_code=303)
    f = await _form(req)
    if _admin_token() and hmac.compare_digest(f.get("token", "").encode(), _admin_token().encode()):
        _reset_fails(ip)
        r = RedirectResponse("/admin", status_code=303)
        r.set_cookie(COOKIE, _new_session(), httponly=True, secure=True, samesite="strict", max_age=SESSION_TTL)
        log.info("admin_login", ip=ip)
        return r
    _record_fail(ip)
    log.warning("admin_login_failed", ip=ip)
    return RedirectResponse("/admin/login?err=" + urllib.parse.quote("口令不对"), status_code=303)


@router.get("/logout")
def logout(req: Request):
    sid = req.cookies.get(COOKIE, "")
    if sid:
        with _auth_lock:
            _sessions.pop(_sid_key(sid), None)
    r = RedirectResponse("/admin/login", status_code=303)
    r.delete_cookie(COOKIE)
    return r


def _guard(req: Request):
    if not _authed(req):
        return RedirectResponse("/admin/login", status_code=303)
    return None


# ---------- 页面框架 ----------

CSS = """
*{box-sizing:border-box}body{margin:0;font:14px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;color:#1d2321;background:#f4f6f5}
header{background:#1f6f5c;color:#fff;padding:10px 24px;display:flex;gap:24px;align-items:center}
header b{font-size:16px}header a{color:#dff2ec;text-decoration:none}header a.on{color:#fff;font-weight:600}
main{max-width:1180px;margin:0 auto;padding:20px 24px 60px}h1{font-size:20px;margin:4px 0 16px}h2{font-size:16px;margin:24px 0 8px}
.card{background:#fff;border-radius:10px;padding:14px 16px;box-shadow:0 1px 2px rgba(0,0,0,.06);margin-bottom:12px}
.narrow{max-width:360px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px}
.stat .n{font-size:24px;font-weight:600}.stat .l{color:#6b7370;font-size:12px}
table{border-collapse:collapse;width:100%;background:#fff;border-radius:10px;overflow:hidden}
th,td{padding:7px 10px;border-bottom:1px solid #eceeed;text-align:left;vertical-align:top}th{background:#f8faf9;font-weight:600;color:#4a524f;font-size:13px}
.tag{display:inline-block;padding:0 6px;border-radius:4px;font-size:12px;background:#e6f1ed;color:#1f6f5c;margin-right:4px}
.tag.red{background:#fdecea;color:#c0392b}.tag.amber{background:#fff4de;color:#b26a00}.tag.grey{background:#eef0ef;color:#6b7370}
.ok{color:#1f6f5c}.bad{color:#c0392b}.muted{color:#7a7f85}pre{white-space:pre-wrap;background:#f8faf9;padding:10px;border-radius:8px;font-size:12.5px;margin:6px 0}
label{display:block;margin:6px 0}input,select,textarea{font:inherit;padding:6px 8px;border:1px solid #cfd6d3;border-radius:6px;width:100%}
textarea{min-height:140px}button,.btn{font:inherit;background:#1f6f5c;color:#fff;border:0;border-radius:6px;padding:6px 12px;cursor:pointer;text-decoration:none;display:inline-block}
button.light,.btn.light{background:#e6f1ed;color:#1f6f5c}button.warn{background:#c0392b}form.inline{display:inline}
.row{display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap}.row>*{flex:0 0 auto}.note{font-size:12px;color:#6b7370}
"""


def _page(title: str, body: str, nav: bool = True, active: str = "") -> HTMLResponse:
    links = [("/admin", "概览", "home"), ("/admin/notices", "通知追踪", "notices"), ("/admin/agents", "智能体", "agents"), ("/admin/test", "测试管理", "test"), ("/admin/maint", "维护", "maint"), ("/admin/alerts", "告警", "alerts")]
    navhtml = "".join(f'<a href="{u}" class="{"on" if k == active else ""}">{t}</a>' for u, t, k in links) if nav else ""
    out = f"""<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{e(title)} · 应约管理端</title><style>{CSS}</style></head><body>
<header><b>应约 · 管理端</b>{navhtml}<span style="flex:1"></span>{'<a href="/admin/logout">退出</a>' if nav else ''}</header>
<main><h1>{e(title)}</h1>{body}</main></body></html>"""
    return HTMLResponse(out, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


def _t(t: dt.datetime | None) -> str:
    return t.astimezone(TZ).strftime("%m-%d %H:%M:%S") if t else "-"


def _mask(addr: str) -> str:
    return logutil.mask_text(addr)


def _who(u) -> str:
    """账号显示名：新账号以邮箱为名，真实学生的邮箱脱敏；测试账号原样显示。"""
    if u is None:
        return "-"
    return u.username if u.is_test or "@" not in u.username else _mask(u.username)


def _pct(xs: list[float], p: float) -> str:
    if not xs:
        return "-"
    xs = sorted(xs)
    return f"{xs[min(len(xs) - 1, int(len(xs) * p))]:.1f}"


def _visible(n: Notice, u: User | None) -> bool:
    return n.demo or bool(u and u.is_test)


STATE_TAG = {"done": ("已处理", ""), "review": ("待核实", "amber"), "irrelevant": ("无关", "grey"),
             "failed": ("失败排队", "red"), "new": ("待处理", "grey"), "ignored": ("已忽略", "grey")}


def _state(s: str) -> str:
    t, c = STATE_TAG.get(s, (s, "grey"))
    return f'<span class="tag {c}">{t}</span>'


# ---------- 概览 ----------

@router.get("", response_class=HTMLResponse)
def home(req: Request):
    if (r := _guard(req)):
        return r
    cur = now()
    d1, d7 = cur - dt.timedelta(hours=24), cur - dt.timedelta(days=7)
    with SessionLocal() as db:
        users = db.scalar(select(func.count(User.id)))
        tests = db.scalar(select(func.count(User.id)).where(User.is_test.is_(True)))
        mbs = db.scalars(select(Mailbox)).all()
        owners = {u.id: u for u in db.scalars(select(User))}
        states = dict(db.execute(select(Notice.state, func.count()).where(Notice.created_at >= d1).group_by(Notice.state)).all())
        by = dict(db.execute(select(Notice.relevance_by, func.count()).where(Notice.created_at >= d1)
                             .group_by(Notice.relevance_by)).all())
        calls = db.scalars(select(LlmCall).where(LlmCall.at >= d1)).all()
        rems = db.scalars(select(Reminder).where(Reminder.due_at >= d7, Reminder.due_at <= cur,
                                           Reminder.state != "cancelled")).all()
        queued = db.scalar(select(func.count(Notice.id)).where(Notice.state == "failed"))
        active = db.scalars(select(Alert).where(Alert.resolved_at.is_(None)).order_by(Alert.first_at)).all()
    total = sum(states.values())
    rev = config.revision()
    head = (f'<p class="muted">线上版本 <code>{e(rev)}</code>（提交号 部署时间）</p>' if rev
            else '<p class="muted">线上版本：未记录（本地开发运行，或不是用 deploy.sh 部署的）</p>')
    if active:
        head += ('<div class="card" style="border-left:4px solid #c0392b"><b class="bad">未恢复的告警 '
                 f'{len(active)} 项</b>' + "".join(
                     f"<div>· [{e(alerts.KIND_LABEL.get(a.kind, a.kind))}] {e(a.message)} "
                     f"<span class=muted>自 {_t(a.first_at)}</span></div>" for a in active)
                 + '<div class="note"><a href="/admin/alerts">查看告警与每日摘要</a></div></div>')
    stat = lambda n, l: f'<div class="card stat"><div class="n">{n}</div><div class="l">{l}</div></div>'  # noqa: E731
    cards = "".join([stat(users, f"账号（测试 {tests}）"), stat(len(mbs), "绑定邮箱"), stat(total, "24 小时新通知"),
                     stat(states.get("done", 0) + states.get("review", 0), "判为相关"), stat(states.get("irrelevant", 0), "判为无关"),
                     stat(states.get("review", 0), "待核实"), stat(queued, "失败排队（全部）")])
    mb_rows = "".join(
        f"<tr><td>{m.id}</td><td>{e(_who(owners[m.user_id])) if m.user_id in owners else '-'}"
        f"{' <span class=tag>测试</span>' if owners.get(m.user_id) and owners[m.user_id].is_test else ''}</td>"
        f"<td>{e(_mask(m.address))}</td><td>{'<span class=ok>正常</span>' if m.state == 'ok' else '<span class=bad>' + e(m.state) + '</span>'}</td>"
        f"<td>{_t(m.last_sync_at)}</td><td>{e(m.last_error or '')}</td></tr>" for m in mbs) or '<tr><td colspan=6 class=muted>暂无</td></tr>'
    by_rows = "".join(f"<tr><td>{e(k or '未判断')}</td><td>{v}</td></tr>" for k, v in sorted(by.items(), key=lambda x: -x[1]))
    llm_rows = ""
    for purpose in sorted({c.purpose for c in calls}):
        cs = [c for c in calls if c.purpose == purpose]
        ms = [c.ms / 1000 for c in cs if c.ok]
        llm_rows += (f"<tr><td>{e(purpose)}</td><td>{len(cs)}</td><td>{sum(not c.ok for c in cs)}</td>"
                     f"<td>{sum(c.attempts - 1 for c in cs)}</td><td>{_pct(ms, .5)}</td><td>{_pct(ms, .9)}</td>"
                     f"<td>{sum(c.tokens_in or 0 for c in cs)}</td><td>{sum(c.tokens_out or 0 for c in cs)}</td></tr>")
    llm_rows = llm_rows or '<tr><td colspan=8 class=muted>24 小时内没有调用</td></tr>'
    fired = [r for r in rems if r.fired_at]
    deliv = [r for r in rems if r.delivered_at]
    fire_lag = [(r.fired_at - r.due_at).total_seconds() for r in fired]
    deliv_lag = [(r.delivered_at - r.due_at).total_seconds() / 60 for r in deliv]
    rem = (f"<tr><td>{len(rems)}</td><td>{len(fired)}</td><td>{_pct(fire_lag, .9)} 秒</td><td>{len(deliv)}</td>"
           f"<td>{_pct(deliv_lag, .5)} / {_pct(deliv_lag, .9)} 分钟</td><td>{sum(r.emailed for r in rems)}</td>"
           f"<td>{sum(r.state == 'muted' for r in rems)}</td></tr>")
    body = f"""{head}<div class="grid">{cards}</div>
<h2>邮箱同步</h2><table><tr><th>#</th><th>账号</th><th>邮箱</th><th>状态</th><th>上次同步</th><th>错误</th></tr>{mb_rows}</table>
<div class="row" style="align-items:flex-start;margin-top:8px">
<div style="flex:1 1 300px"><h2>相关性判断来源（24 小时）</h2><table><tr><th>来源</th><th>条数</th></tr>{by_rows or '<tr><td colspan=2 class=muted>暂无</td></tr>'}</table>
<p class="note">rule:* 为规则直接判定，llm 为交给大模型，share 为学生分享导入。</p></div>
<div style="flex:2 1 520px"><h2>大模型调用（24 小时）</h2><table><tr><th>用途</th><th>次数</th><th>失败</th><th>重试</th><th>P50 秒</th><th>P90 秒</th><th>输入 token</th><th>输出 token</th></tr>{llm_rows}</table></div></div>
<h2>提醒（近 7 天已到点）</h2><table><tr><th>应到点</th><th>已触发</th><th>触发延迟 P90</th><th>已在手机显示</th><th>显示延迟 P50 / P90</th><th>同时发邮件</th><th>模式静音</th></tr>{rem}</table>
<p class="note">测试版尚未接入推送：显示延迟取决于 App 何时拉取。数据只含统计，不含通知内容。服务器时间 {_t(cur)}。</p>"""
    return _page("运行概览", body, active="home")


# ---------- 通知追踪 ----------

@router.get("/notices", response_class=HTMLResponse)
def notices(req: Request, state: str = "", user: int = 0, q: str = ""):
    if (r := _guard(req)):
        return r
    with SessionLocal() as db:
        owners = {u.id: u for u in db.scalars(select(User))}
        stmt = select(Notice).order_by(Notice.id.desc()).limit(150)
        if state:
            stmt = stmt.where(Notice.state == state)
        if user:
            stmt = stmt.where(Notice.user_id == user)
        if q:
            stmt = stmt.where(Notice.trace_id == q.strip())
        rows = db.scalars(stmt).all()
    tr = ""
    for n in rows:
        u = owners.get(n.user_id)
        subj = e(n.subject or "") if _visible(n, u) else '<span class="muted">（真实学生的内容不在后台显示）</span>'
        src = "分享" if n.source == "share" else ("垃圾邮件" if n.folder == "junk" else "收件箱")
        tr += (f"<tr><td><a href='/admin/notices/{n.id}'>{n.id}</a></td><td>{_t(n.received_at)}</td>"
               f"<td>{e(_who(u))}{' <span class=tag>测试</span>' if u and u.is_test else ''}</td>"
               f"<td>{src}{DEMO_TAG if n.demo else ''}</td><td>{_state(n.state)}</td>"
               f"<td>{e(n.relevance_by or '')}</td><td>{subj}</td><td><code>{e(n.trace_id)}</code></td></tr>")
    opts = "".join(f'<option value="{k}" {"selected" if k == state else ""}>{v[0]}</option>' for k, v in STATE_TAG.items())
    uopts = "".join(f'<option value="{u.id}" {"selected" if u.id == user else ""}>{e(_who(u))}</option>' for u in owners.values())
    body = f"""<form class="row card" method="get">
<label>状态<select name="state"><option value="">全部</option>{opts}</select></label>
<label>账号<select name="user"><option value="0">全部</option>{uopts}</select></label>
<label>追踪编号<input name="q" value="{e(q)}" placeholder="如 3f2a9c1b7d4e"></label><button>筛选</button></form>
<table><tr><th>#</th><th>收到</th><th>账号</th><th>来源</th><th>结果</th><th>判断依据</th><th>主题</th><th>追踪编号</th></tr>{tr or '<tr><td colspan=8 class=muted>暂无</td></tr>'}</table>
<p class="note">最多显示最近 150 条。点编号看该条通知的完整处理过程。</p>"""
    return _page("通知追踪", body, active="notices")


def _log_lines(trace: str, limit: int = 80) -> list[dict]:
    """按追踪编号检索运行日志（日志本身不含通知内容）。"""
    out: list[dict] = []
    files = sorted(Path(config.LOG_DIR).glob("yingyue.log*"), key=lambda p: p.stat().st_mtime, reverse=True)[:7]
    for f in files:
        try:
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if f'"trace": "{trace}"' in line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
        except OSError:
            continue
    return sorted(out, key=lambda d: d.get("ts", ""))[-limit:]


@router.get("/notices/{nid}", response_class=HTMLResponse)
def notice_detail(req: Request, nid: int):
    if (r := _guard(req)):
        return r
    with SessionLocal() as db:
        n = db.get(Notice, nid)
        if n is None:
            return _page("通知不存在", "<p>没有这条通知。</p>", active="notices")
        u = db.get(User, n.user_id)
        vis = _visible(n, u)
        job = db.get(Job, n.job_id) if n.job_id else None
        ev = db.get(Event, n.event_id) if n.event_id else None
        rems = db.scalars(select(Reminder).where(Reminder.event_id == n.event_id)).all() if n.event_id else []
        calls = db.scalars(select(LlmCall).where(LlmCall.trace_id == n.trace_id)).all()
    steps = [("收到", f"{_t(n.received_at)} · {'分享导入' if n.source == 'share' else ('垃圾邮件' if n.folder == 'junk' else '收件箱')}"
              + (" · 演示数据" if n.demo else "")),
             ("相关性判断", f"{e(n.relevance_by or '未判断')}" + (f"：{e(n.relevance_reason or '')}" if vis or (n.relevance_by or '').startswith('rule') else "")),
             ("处理结果", _state(n.state) + (" · " + e("、".join(n.review_reasons or [])) if n.review_reasons else "")),
             ("归并", (f"岗位 #{job.id}" + (f" {e(job.company)} {e(job.position or '')}" if vis else "") if job else "未归到岗位")
              + (f" → 事项 #{ev.id}（{e(ev.stage)}）" if ev else ""))]
    head = "".join(f"<tr><th style='width:120px'>{k}</th><td>{v}</td></tr>" for k, v in steps)
    content = ""
    if vis:
        res = n.resolved or {}
        content = f"""<h2>原文</h2><div class="card"><b>{e(n.subject or '')}</b><div class="muted">{e(n.sender or '')}</div>
<pre>{e(n.body or '（正文已丢弃）')}</pre></div>
<h2>大模型抽取（原样）</h2><pre>{e(json.dumps(n.extraction, ensure_ascii=False, indent=1)) if n.extraction else '无'}</pre>
<h2>程序推算与标记</h2><pre>{e(json.dumps(res, ensure_ascii=False, indent=1)) if res else '无'}</pre>"""
        if ev:
            content += f"""<h2>事项 #{ev.id} 当前状态</h2><table>
<tr><th>开始</th><td>{_t(ev.start_at)}</td><th>最晚入场</th><td>{_t(ev.latest_entry_at)}</td><th>结束/完成截止</th><td>{_t(ev.end_at)}</td></tr>
<tr><th>确认方式</th><td>{e(ev.confirm_method or '-')}</td><th>确认截止</th><td>{_t(ev.confirm_deadline)}</td><th>原定时间</th><td>{_t(ev.previous_start)}</td></tr>
<tr><th>已取消</th><td>{'是' if ev.cancelled else '否'}</td><th>已确认</th><td>{'是' if ev.confirmed else '否'}</td><th>把握</th><td>{e(ev.confidence)}</td></tr></table>"""
    else:
        content = '<p class="note">这是真实学生的通知：后台只显示处理过程，不显示主题、正文和抽取内容（见 02 §2.3.9）。</p>'
    rem_rows = "".join(f"<tr><td>{r.id}</td><td>{e(r.kind)}</td><td>{e(r.level)}</td><td>{_t(r.due_at)}</td><td>{e(r.state)}</td>"
                       f"<td>{_t(r.fired_at)}</td><td>{_t(r.delivered_at)}</td><td>{'是' if r.emailed else ''}</td>"
                       f"<td>{e(r.title) if vis else ''}</td></tr>" for r in rems)
    call_rows = "".join(f"<tr><td>{_t(c.at)}</td><td>{e(c.purpose)}</td><td>{'成功' if c.ok else '<span class=bad>失败</span>'}</td>"
                        f"<td>{c.ms / 1000:.1f}</td><td>{c.attempts}</td><td>{c.tokens_in or ''}</td><td>{c.tokens_out or ''}</td>"
                        f"<td>{e(c.error or '')}</td></tr>" for c in calls)
    logs = _log_lines(n.trace_id)
    log_rows = "".join(
        f"<tr><td>{e(d.get('ts', '')[11:23])}</td><td>{e(d.get('mod', ''))}</td><td>{e(d.get('event', ''))}</td>"
        f"<td><code>{e(json.dumps({k: v for k, v in d.items() if k not in ('ts', 'mod', 'event', 'trace', 'level')}, ensure_ascii=False))}</code></td></tr>"
        for d in logs)
    body = f"""<p class="muted">追踪编号 <code>{e(n.trace_id)}</code> · 账号 {e(_who(u))}{' （测试账号）' if u and u.is_test else ''}</p>
<table>{head}</table>{content}
<h2>大模型调用</h2><table><tr><th>时间</th><th>用途</th><th>结果</th><th>耗时 秒</th><th>次数</th><th>输入 token</th><th>输出 token</th><th>错误</th></tr>{call_rows or '<tr><td colspan=8 class=muted>没有调用大模型（规则直接判定）</td></tr>'}</table>
<h2>为该事项排的提醒</h2><table><tr><th>#</th><th>类型</th><th>级别</th><th>应到点</th><th>状态</th><th>触发</th><th>手机显示</th><th>邮件</th><th>标题</th></tr>{rem_rows or '<tr><td colspan=9 class=muted>无</td></tr>'}</table>
<h2>运行日志（按追踪编号）</h2><table><tr><th>时间</th><th>模块</th><th>事件</th><th>字段</th></tr>{log_rows or '<tr><td colspan=4 class=muted>日志中没有找到</td></tr>'}</table>"""
    return _page(f"通知 #{n.id} 的处理过程", body, active="notices")


# ---------- 测试管理 ----------

def _test_users(db) -> list[User]:
    return db.scalars(select(User).where(User.is_test.is_(True)).order_by(User.id)).all()


@router.get("/test", response_class=HTMLResponse)
def test_page(req: Request, user: int = 0, run: str = "", msg: str = ""):
    if (r := _guard(req)):
        return r
    with SessionLocal() as db:
        tus = _test_users(db)
        others = db.scalars(select(User).where(User.is_test.is_(False))).all()
        cur = next((u for u in tus if u.id == user), tus[0] if tus else None)
        mb = db.scalars(select(Mailbox).where(Mailbox.user_id == cur.id)).first() if cur else None
        counts = {}
        if cur:
            counts = {"岗位": db.scalar(select(func.count(Job.id)).where(Job.user_id == cur.id)),
                      "事项": db.scalar(select(func.count(Event.id)).where(Event.user_id == cur.id)),
                      "通知": db.scalar(select(func.count(Notice.id)).where(Notice.user_id == cur.id))}
    notice = f'<div class="card">{e(msg)}</div>' if msg else ""
    uopts = "".join(f'<option value="{u.id}" {"selected" if cur and u.id == cur.id else ""}>{e(_who(u))}</option>' for u in tus)
    mark_opts = "".join(f'<option value="{u.id}">{e(_who(u))}</option>' for u in others)
    can_mail = testkit.sender_configured() and mb is not None
    mail_note = ("可用：寄到 " + e(_mask(mb.address))) if can_mail else (
        "不可用：" + ("该测试账号未绑定邮箱" if mb is None else "服务端 .env 未配置 TEST_SENDER_*（测试发件箱）"))
    acct = f"""<div class="card"><div class="row">
<form method="get" class="row"><label>当前测试账号<select name="user" onchange="this.form.submit()">{uopts or '<option>（还没有）</option>'}</select></label></form>
<span class="muted">{' · '.join(f'{k} {v}' for k, v in counts.items())}</span>
<span class="note">邮件投递：{mail_note}</span></div>
<div class="row" style="margin-top:10px">
<form method="post" action="/admin/test/account" class="row"><label>新建测试账号<input name="username" placeholder="邮箱（App 登录用）"></label>
<label>密码<input name="password" type="password" placeholder="至少 6 位"></label><button class="light">新建</button></form>
<form method="post" action="/admin/test/mark" class="row"><label>把已有账号标为测试账号<select name="uid">{mark_opts}</select></label><button class="light">标记</button></form>
{f'<form method="post" action="/admin/test/reset" class="inline" onsubmit="return confirm(&quot;清空该测试账号的全部岗位、事项、通知和提醒？&quot;)"><input type="hidden" name="uid" value="{cur.id}"><button class="warn">清空该账号数据</button></form>' if cur else ''}
</div><p class="note">测试账号在 App 里用同样的用户名密码登录。管理端只能向测试账号投放，不能填写任意收件人。</p></div>"""
    sc_html = ""
    for sc in testkit.SCENARIOS:
        steps = "".join(
            f"""<tr><td>{i}</td><td><b>{e(st.subject)}</b><div class="note">{e(st.note)}</div></td><td style="white-space:nowrap">
<form method="post" action="/admin/test/send" class="inline"><input type="hidden" name="uid" value="{cur.id if cur else 0}">
<input type="hidden" name="sc" value="{sc.key}"><input type="hidden" name="steps" value="{i}"><input type="hidden" name="run" value="{e(run)}">
<button name="mode" value="inject" class="light">注入</button> <button name="mode" value="mail" class="light" {'disabled' if not can_mail else ''}>邮件投递</button></form></td></tr>"""
            for i, st in enumerate(sc.steps, 1))
        sc_html += f"""<div class="card"><div class="row" style="justify-content:space-between"><div><b>{e(sc.title)}</b> <span class="note">{e(sc.desc)}</span></div>
<form method="post" action="/admin/test/send" class="inline"><input type="hidden" name="uid" value="{cur.id if cur else 0}"><input type="hidden" name="sc" value="{sc.key}">
<input type="hidden" name="steps" value="all"><button name="mode" value="inject">整套注入并逐步核对</button></form></div>
<table style="margin-top:8px"><tr><th>#</th><th>模拟来信</th><th>投放</th></tr>{steps}</table></div>"""
    run_html = _run_html(run) if run else ""
    custom = f"""<div class="card"><b>自定义来信</b> <span class="note">正文里可写 {{d+3}} 表示"3 天后的日期"，如 {{d+1}} 18:00</span>
<form method="post" action="/admin/test/custom"><input type="hidden" name="uid" value="{cur.id if cur else 0}">
<div class="row"><label style="flex:1 1 260px">发件人（虚构）<input name="sender" value="hr@company-sim.com"></label>
<label style="flex:2 1 400px">主题<input name="subject" placeholder="如：某某科技 二面邀请"></label></div>
<label>正文<textarea name="body" placeholder="同学你好，你的二面安排在{{d+2}} 14:00……"></textarea></label>
<button name="mode" value="inject">注入</button> <button name="mode" value="mail" class="light" {'disabled' if not can_mail else ''}>邮件投递</button></form></div>"""
    co_html = _companies_html(cur, can_mail) if cur else ""
    body = (acct + notice + run_html + f'<div id="batch">{_batch_html()}</div>' + co_html
            + "<h2>专项剧本</h2>" + sc_html + "<h2>自定义</h2>" + custom + BATCH_JS)
    if not tus:
        body = notice + acct + '<p class="muted">先新建一个测试账号，或把已有账号标为测试账号。</p>'
    return _page("测试管理", body, active="test")


def _run_html(run_id: str) -> str:
    rec = RUNS.get(run_id)
    if not rec:
        return ""
    rows = ""
    for s in rec["steps"]:
        checks = s.get("checks")
        if checks is None:
            ck = '<span class="muted">已寄出，等邮箱同步后点"核对"</span>'
        else:
            ck = "<br>".join(f"{'<span class=ok>✓</span>' if c.ok else '<span class=bad>✗</span>'} {e(c.name)} <span class='note'>{e(c.detail)}</span>"
                             for c in checks) or '<span class="muted">本步没有核对项</span>'
        link = f"<a href='/admin/notices/{s['notice_id']}'>#{s['notice_id']}</a>" if s.get("notice_id") else "-"
        rows += f"<tr><td>{s['i']}</td><td>{e(s['subject'])}</td><td>{e(s['mode'])}</td><td>{link}</td><td>{ck}</td></tr>"
    allc = [c for s in rec["steps"] for c in (s.get("checks") or [])]
    summary = f"{sum(c.ok for c in allc)}/{len(allc)} 项通过" if allc else ""
    return f"""<div class="card"><div class="row" style="justify-content:space-between"><b>本次运行（{e(rec['title'])}） {summary}</b>
<form method="post" action="/admin/test/check" class="inline"><input type="hidden" name="run" value="{e(run_id)}"><button class="light">核对最新一步</button></form></div>
<table style="margin-top:8px"><tr><th>#</th><th>来信</th><th>方式</th><th>通知</th><th>核对</th></tr>{rows}</table>
<p class="note">日期按投放当天推算；核对项检查的是投放完该步时应有的状态。</p></div>"""


def _redirect(uid: int, run: str = "", msg: str = "") -> RedirectResponse:
    q = urllib.parse.urlencode({k: v for k, v in {"user": uid, "run": run, "msg": msg}.items() if v})
    return RedirectResponse(f"/admin/test?{q}", status_code=303)


def _test_user(db, uid: int) -> User | None:
    u = db.get(User, int(uid or 0))
    return u if u is not None and u.is_test else None


@router.post("/test/account")
async def test_account(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    name, pw = f.get("username", "").strip(), f.get("password", "")
    if len(name) < 2 or len(pw) < 6:
        return _redirect(0, msg="账号至少 2 位、密码至少 6 位")
    with SessionLocal() as db:
        name = name.lower() if "@" in name else name
        if db.scalars(select(User).where((User.username == name) | (User.email == name))).first():
            return _redirect(0, msg="账号已存在")
        u = User(username=name, email=name if "@" in name else None, pw_hash=security.hash_password(pw), is_test=True)
        db.add(u)
        db.commit()
        log.info("test_account_created", user=u.id)
        return _redirect(u.id, msg=f"已新建测试账号 {name}，可在 App 中登录")


@router.post("/test/mark")
async def test_mark(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    with SessionLocal() as db:
        u = db.get(User, int(f.get("uid") or 0))
        if u is None:
            return _redirect(0, msg="账号不存在")
        u.is_test = True
        db.commit()
        log.info("test_account_marked", user=u.id)
        return _redirect(u.id, msg=f"已把 {u.username} 标为测试账号：其通知内容将在后台可见")


@router.post("/test/reset")
async def test_reset(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    with SessionLocal() as db:
        u = _test_user(db, f.get("uid"))
        if u is None:
            return _redirect(0, msg="只能清空测试账号")
        testkit.reset_user(db, u)
        for k in [k for k in SENT if k[0] == u.id]:
            SENT.pop(k, None)
        log.info("test_account_reset", user=u.id)
        return _redirect(u.id, msg=f"已清空 {u.username} 的业务数据")


@router.post("/test/send")
async def test_send(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    mode = f.get("mode", "inject")
    sc = testkit.scenario(f.get("sc", "main"))
    with SessionLocal() as db:
        u = _test_user(db, f.get("uid"))
        if u is None:
            return _redirect(0, msg="只能向测试账号投放")
        uid = u.id
    run_id = f.get("run") if f.get("run") in RUNS and RUNS[f["run"]]["sc"] == sc.key and f.get("steps") != "all" else secrets.token_hex(4)
    rec = RUNS.setdefault(run_id, {"sc": sc.key, "title": sc.title, "uid": uid, "base": dt.datetime.now(TZ).date(), "steps": []})
    idx = range(1, len(sc.steps) + 1) if f.get("steps") == "all" else [int(f.get("steps", "1"))]
    if not _run_lock.acquire(blocking=False):
        return _redirect(uid, run_id, "上一个投放还在进行，请稍后")
    try:
        for i in idx:
            st = sc.steps[i - 1]
            with SessionLocal() as db:
                u = db.get(User, uid)
                if mode == "mail":
                    try:
                        testkit.mail(db, u, st, rec["base"])
                    except Exception as ex:  # noqa: BLE001
                        return _redirect(uid, run_id, f"寄送失败：{type(ex).__name__} {ex}")
                    rec["steps"].append({"i": i, "subject": st.subject, "mode": "邮件投递", "notice_id": None, "checks": None, "sc": sc.key})
                else:
                    n = testkit.inject(db, u, st, rec["base"])
                    checks = st.checks(db, uid, rec["base"])
                    rec["steps"].append({"i": i, "subject": st.subject, "mode": "注入", "notice_id": n.id, "checks": checks, "sc": sc.key})
    finally:
        _run_lock.release()
    return _redirect(uid, run_id)


@router.post("/test/check")
async def test_check(req: Request):
    """邮件投递的步骤：邮箱同步处理完后，核对最新一步。"""
    if (r := _guard(req)):
        return r
    f = await _form(req)
    rec = RUNS.get(f.get("run", ""))
    if not rec or not rec["steps"]:
        return _redirect(0, msg="没有可核对的运行")
    s = rec["steps"][-1]
    st = testkit.scenario(s["sc"]).steps[s["i"] - 1]
    with SessionLocal() as db:
        n = db.scalars(select(Notice).where(Notice.user_id == rec["uid"], Notice.subject == st.subject)
                       .order_by(Notice.id.desc())).first()
        if n is None or n.state in ("new",):
            return _redirect(rec["uid"], f["run"], "邮箱里还没同步到或还在处理，稍等一两分钟再核对")
        s["notice_id"] = n.id
        s["checks"] = st.checks(db, rec["uid"], rec["base"])
    return _redirect(rec["uid"], f["run"])


@router.post("/test/custom")
async def test_custom(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    import re
    base = dt.datetime.now(TZ).date()
    body = re.sub(r"\{d\+(\d+)\}", lambda m: testkit.dtext(int(m.group(1)), base), f.get("body", ""))
    subject = f.get("subject", "").strip() or "（无主题）"
    sender = f.get("sender", "").strip() or "hr@company-sim.com"
    if "-sim" not in sender:
        return _redirect(int(f.get("uid") or 0), msg="发件人必须是虚构域名（含 -sim），避免冒充真实公司")
    st = testkit.Step(subject, lambda b: body, "自定义", sender=sender)
    with SessionLocal() as db:
        u = _test_user(db, f.get("uid"))
        if u is None:
            return _redirect(0, msg="只能向测试账号投放")
        if f.get("mode") == "mail":
            try:
                testkit.mail(db, u, st, base)
            except Exception as ex:  # noqa: BLE001
                return _redirect(u.id, msg=f"寄送失败：{type(ex).__name__} {ex}")
            return _redirect(u.id, msg="已寄出，邮箱同步后会出现在通知追踪中")
        n = testkit.inject(db, u, st, base)
        return RedirectResponse(f"/admin/notices/{n.id}", status_code=303)



# ---------- 测试管理：公司剧本 ----------

SENT: dict[tuple[int, str, int], str] = {}  # (账号, 公司, 第几封) → "已注入" / "已寄出"（内存，重启即清）
BATCH: dict = {}  # 当前定时投放（同一时间只有一个；内存，重启即停）
_batch_lock = threading.Lock()
MIN_EVERY = 5  # 定时投放最短间隔（秒）

CO_CSS = """<style>
.chips{display:flex;flex-wrap:wrap;gap:4px}.chip{font-size:12px;padding:1px 7px;border-radius:10px;background:#eef0ef;color:#4a524f;text-decoration:none;white-space:nowrap}
.chip:hover{background:#dfe5e2}.chip.sent{background:#e6f1ed;color:#1f6f5c}.chip.sent::before{content:"✓ "}.chip.wait{background:#fff4de;color:#b26a00}
.chip.wait::before{content:"⏱ "}.chip.cur{background:#1f6f5c;color:#fff}input[type=checkbox]{width:auto;margin:0 4px 0 0;vertical-align:middle}label.inl{display:inline-flex;align-items:center;margin:0}
.co td{padding:6px 10px}.co td:first-child{width:28px}
</style>"""


def _step_status(db, uid: int) -> dict[tuple[str, int], str]:
    """每封剧本来信对该测试账号的投放状态：已收到（系统里有这条通知）/ 已寄出（等邮箱同步）/ 已注入。"""
    subs = set(db.scalars(select(Notice.subject).where(Notice.user_id == uid, Notice.demo.is_(True))))
    queued = {(it["c"], it["i"]) for it in BATCH.get("items", []) if BATCH.get("uid") == uid and it["status"] == "待发" and not BATCH.get("done")}
    out = {}
    for co in companies.COMPANIES:
        for i, st in enumerate(co.steps, 1):
            if st.subject in subs:
                out[(co.key, i)] = "已收到"
            elif (uid, co.key, i) in SENT:
                out[(co.key, i)] = SENT[(uid, co.key, i)]
            elif (co.key, i) in queued:
                out[(co.key, i)] = "排队中"
    return out


def _companies_html(cur: User, can_mail: bool) -> str:
    with SessionLocal() as db:
        stat = _step_status(db, cur.id)
    rows = ""
    for co in companies.COMPANIES:
        done = sum(1 for i in range(1, len(co.steps) + 1) if (co.key, i) in stat and stat[(co.key, i)] != "排队中")
        chips = "".join(
            f'<a class="chip {"sent" if stat.get((co.key, i)) in ("已收到", "已注入", "已寄出") else "wait" if stat.get((co.key, i)) == "排队中" else ""}" '
            f'title="{e(st.subject)}{("（" + stat[(co.key, i)] + "）") if (co.key, i) in stat else ""}" '
            f'href="/admin/test/mail?user={cur.id}&c={co.key}&i={i}">{i} {e(st.label)}</a>'
            for i, st in enumerate(co.steps, 1))
        rows += (f'<tr><td><input type="checkbox" name="c" value="{co.key}" class="pick"></td>'
                 f'<td><b>{e(co.name)}</b><div class="note">{e(co.position)} · {e(co.type_note)}</div></td>'
                 f'<td><div class="chips">{chips}</div></td><td class="note" style="white-space:nowrap">{done}/{len(co.steps)}<br>止于 {e(co.progress)}</td></tr>')
    total = sum(len(c.steps) for c in companies.COMPANIES)
    return f"""{CO_CSS}<h2>公司剧本 <span class="note">{len(companies.COMPANIES)} 家虚构公司、{total} 封来信；流程长短不一，有的刚网申，有的已到 Offer。点某一封看正文、单独发送；勾选公司后可定时排队投放</span></h2>
<form method="post" action="/admin/test/batch" class="card" onsubmit="return pickCheck(this)">
<input type="hidden" name="uid" value="{cur.id}">
<div class="row" style="align-items:center">
<label class="inl"><input type="checkbox" id="pickall" onclick="document.querySelectorAll('.pick').forEach(x=>x.checked=this.checked)">全选</label>
<label class="inl">每隔&nbsp;<input name="every" type="number" min="1" value="5" style="width:72px">&nbsp;<select name="unit" style="width:auto"><option value="60">分钟</option><option value="1">秒</option></select>&nbsp;发一封</label>
<label class="inl">方式&nbsp;<select name="mode" style="width:auto"><option value="inject">直接注入</option><option value="mail" {'' if can_mail else 'disabled'}>邮件投递{'' if can_mail else '（不可用）'}</option></select></label>
<label class="inl"><input type="checkbox" name="skip" value="1" checked>跳过已投放的</label>
<button>开始定时投放</button></div>
<p class="note">选中公司的来信按各自流程顺序排成一队，公司之间轮流：先发各家的第 1 封，再发各家的第 2 封……第一封立即发出，之后每隔设定时间发一封。来信日期按实际发出当天推算。服务重启会中断定时投放（已发出的不受影响）。</p>
<table class="co"><tr><th></th><th>公司</th><th>流程（✓ 已投放，⏱ 排队中）</th><th>进度</th></tr>{rows}</table></form>"""


def _send_company_step(uid: int, co: companies.Company, i: int, mode: str) -> tuple[str, int | None]:
    """投放某公司第 i 封；返回（状态文字，通知 id）。失败抛异常。"""
    st = co.steps[i - 1]
    base = dt.datetime.now(TZ).date()
    with SessionLocal() as db:
        u = db.get(User, uid)
        if u is None or not u.is_test:
            raise ValueError("只能向测试账号投放")
        if mode == "mail":
            testkit.mail(db, u, st, base)
            SENT[(uid, co.key, i)] = "已寄出"
            return "已寄出", None
        n = testkit.inject(db, u, st, base)
        SENT[(uid, co.key, i)] = "已注入"
        return "已注入", n.id


@router.get("/test/mail", response_class=HTMLResponse)
def test_mail_page(req: Request, c: str, i: int = 1, user: int = 0, msg: str = "", n: int = 0):
    """查看某公司某一封来信的正文（按今天推算日期），并可单独发送。"""
    if (r := _guard(req)):
        return r
    try:
        co = companies.company(c)
        st = co.steps[i - 1]
    except (KeyError, IndexError):
        return _redirect(user, msg="没有这封来信")
    base = dt.datetime.now(TZ).date()
    with SessionLocal() as db:
        u = _test_user(db, user)
        mb = db.scalars(select(Mailbox).where(Mailbox.user_id == u.id)).first() if u else None
        stat = _step_status(db, u.id).get((co.key, i)) if u else None
    can_mail = testkit.sender_configured() and mb is not None
    nav = "".join(f'<a class="chip {"cur" if j == i else ""}" href="/admin/test/mail?user={user}&c={co.key}&i={j}">{j} {e(s.label)}</a>'
                  for j, s in enumerate(co.steps, 1))
    tip = f'<div class="card">{e(msg)}{f" <a href=/admin/notices/{n}>查看通知 #{n}</a>" if n else ""}</div>' if msg else ""
    send = (f"""<form method="post" action="/admin/test/company/send" class="row" style="align-items:center">
<input type="hidden" name="uid" value="{u.id}"><input type="hidden" name="c" value="{co.key}"><input type="hidden" name="i" value="{i}">
<button name="mode" value="inject">直接注入</button><button name="mode" value="mail" class="light" {'' if can_mail else 'disabled'}>邮件投递</button>
<span class="note">发给测试账号 {e(_who(u))}{('；本封状态：' + stat) if stat else ''}{'' if can_mail else '；邮件投递不可用：' + ('未绑定邮箱' if mb is None else '服务端未配置测试发件箱')}</span></form>"""
            if u else '<p class="note">先在测试管理页选一个测试账号。</p>')
    body = f"""{CO_CSS}<p><a href="/admin/test?user={user}">← 返回测试管理</a></p>{tip}
<div class="card"><b>{e(co.name)}</b> <span class="note">{e(co.position)} · {e(co.type_note)} · 共 {len(co.steps)} 封</span>
<div class="chips" style="margin-top:8px">{nav}</div></div>
<div class="card"><div class="note">第 {i} 封 · {e(st.label)} · {e(st.note)}</div>
<table style="margin:8px 0"><tr><th style="width:80px">发件人</th><td>{e(st.from_name)} &lt;{e(st.sender)}&gt;</td></tr>
<tr><th>主题</th><td><b>{e(st.subject)}</b></td></tr></table>
<pre>{e(st.body(base) + testkit.DEMO_FOOTER)}</pre>
<p class="note">正文日期按今天推算；实际发出时按发出当天推算。邮件投递时发件地址是服务端的测试发件箱，显示名为"{e(st.from_name)}"。</p>
{send}</div>"""
    return _page(f"{co.name} · 第 {i} 封", body, active="test")


@router.post("/test/company/send")
async def test_company_send(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    uid, c, i = int(f.get("uid") or 0), f.get("c", ""), int(f.get("i") or 1)
    try:
        co = companies.company(c)
        co.steps[i - 1]
    except (KeyError, IndexError):
        return _redirect(uid, msg="没有这封来信")
    back = f"/admin/test/mail?user={uid}&c={c}&i={i}"
    try:
        status, nid = _send_company_step(uid, co, i, f.get("mode", "inject"))
    except Exception as ex:  # noqa: BLE001
        return RedirectResponse(back + "&" + urllib.parse.urlencode({"msg": f"发送失败：{type(ex).__name__} {ex}"}), status_code=303)
    log.info("company_step_sent", user=uid, company=c, step=i, mode=status)
    msg = f"{status}：{co.steps[i - 1].subject}" + ("，邮箱同步后会出现在通知追踪中" if status == "已寄出" else "")
    return RedirectResponse(back + "&" + urllib.parse.urlencode({"msg": msg, "n": nid or 0}), status_code=303)


# ---------- 测试管理：定时投放 ----------

def _fmt_secs(s: float) -> str:
    s = int(s)
    return f"{s // 60} 分 {s % 60} 秒" if s >= 60 else f"{s} 秒"


def _batch_html() -> str:
    b = BATCH
    if not b:
        return ""
    items = b["items"]
    sent = [x for x in items if x["status"] != "待发"]
    ok = sum(1 for x in sent if not x["status"].startswith("失败"))
    if b.get("done"):
        head = f'<b>定时投放{"已取消" if b.get("cancelled") else "已完成"}</b>：发出 {ok}/{len(items)} 封' + (f'，失败 {len(sent) - ok} 封' if len(sent) > ok else "")
        ctl = '<button name="act" value="clear" class="light">收起</button>'
    else:
        nxt = next((x for x in items if x["status"] == "待发"), None)
        when = "已暂停" if b["paused"] else ("正在发送…" if b.get("sending") else f'约 {_fmt_secs(b["remaining"])} 后')
        head = (f'<b>定时投放进行中</b>：已发 {len(sent)}/{len(items)} 封，每 {_fmt_secs(b["every"])} 一封，{"直接注入" if b["mode"] == "inject" else "邮件投递"}'
                + (f'<br>下一封：{e(nxt["company"])} 第 {nxt["i"]} 封「{e(nxt["label"])}」，{when}' if nxt else ""))
        ctl = (f'<button name="act" value="{"resume" if b["paused"] else "pause"}" class="light">{"继续" if b["paused"] else "暂停"}</button> '
               '<button name="act" value="cancel" class="warn" onclick="return confirm(\'取消剩余的定时投放？\')">取消</button>')
    rows = ""
    for k, x in enumerate(items, 1):
        link = f'<a href="/admin/notices/{x["n"]}">#{x["n"]}</a>' if x.get("n") else ""
        rows += (f'<tr><td>{k}</td><td>{e(x["company"])}</td><td>{x["i"]} {e(x["label"])}</td><td>{e(x["status"])}</td>'
                 f'<td>{e(x.get("at", ""))}</td><td>{link}</td></tr>')
    return f"""<div class="card"><div class="row" style="justify-content:space-between;align-items:center"><div>{head}</div>
<form method="post" action="/admin/test/batch/ctl" class="inline"><input type="hidden" name="uid" value="{b['uid']}">{ctl}</form></div>
<details style="margin-top:8px"><summary class="note">投放清单（{len(items)} 封）</summary>
<table style="margin-top:6px"><tr><th>#</th><th>公司</th><th>来信</th><th>状态</th><th>发出时间</th><th>通知</th></tr>{rows}</table></details></div>"""


BATCH_JS = """<script>
function pickCheck(f){if(!f.querySelector('.pick:checked')){alert('先勾选要投放的公司');return false}return true}
(function poll(){var box=document.getElementById('batch');if(!box)return;
setTimeout(function(){fetch('/admin/test/batch/status').then(r=>r.ok?r.text():null).then(t=>{if(t!==null){var open=box.querySelector('details[open]');box.innerHTML=t;if(open){var d=box.querySelector('details');if(d)d.open=true}}poll()}).catch(poll)},3000)})();
</script>"""


def _batch_worker(b: dict) -> None:
    for k, it in enumerate(b["items"]):
        if k > 0:
            while b["remaining"] > 0:
                if b["cancel"].is_set():
                    break
                time.sleep(0.5)
                if not b["paused"]:
                    b["remaining"] -= 0.5
        if b["cancel"].is_set():
            break
        t0 = time.monotonic()
        b["sending"] = True
        try:
            status, nid = _send_company_step(b["uid"], companies.company(it["c"]), it["i"], b["mode"])
            it.update(status=status, n=nid)
        except Exception as ex:  # noqa: BLE001
            it["status"] = f"失败：{type(ex).__name__} {ex}"[:120]
            log.warning("batch_step_failed", company=it["c"], step=it["i"], error=type(ex).__name__)
        it["at"] = dt.datetime.now(TZ).strftime("%H:%M:%S")
        b["sending"] = False
        b["remaining"] = max(0.0, b["every"] - (time.monotonic() - t0))  # 间隔从上一封开始发出时算
    b["done"] = True
    b["cancelled"] = b["cancel"].is_set()
    log.info("batch_done", user=b["uid"], sent=sum(1 for x in b["items"] if x["status"] != "待发"), total=len(b["items"]))


@router.post("/test/batch")
async def test_batch(req: Request):
    if (r := _guard(req)):
        return r
    q = urllib.parse.parse_qs((await req.body()).decode(), keep_blank_values=True)
    uid = int((q.get("uid") or ["0"])[0] or 0)
    keys = q.get("c", [])
    mode = (q.get("mode") or ["inject"])[0]
    skip = bool(q.get("skip"))
    try:
        every = max(MIN_EVERY, int(float((q.get("every") or ["5"])[0]) * int((q.get("unit") or ["60"])[0])))
    except ValueError:
        return _redirect(uid, msg="间隔要填数字")
    with SessionLocal() as db:
        u = _test_user(db, uid)
        if u is None:
            return _redirect(0, msg="只能向测试账号投放")
        if mode == "mail" and not (testkit.sender_configured() and db.scalars(select(Mailbox).where(Mailbox.user_id == uid)).first()):
            return _redirect(uid, msg="邮件投递不可用：测试账号未绑定邮箱，或服务端未配置测试发件箱")
        stat = _step_status(db, uid) if skip else {}
    cos = [c for c in companies.COMPANIES if c.key in keys]
    if not cos:
        return _redirect(uid, msg="先勾选要投放的公司")
    lanes = [[(c, i) for i in range(1, len(c.steps) + 1) if (c.key, i) not in stat] for c in cos]
    items = [{"c": lane[r][0].key, "company": lane[r][0].name, "i": lane[r][1], "label": lane[r][0].steps[lane[r][1] - 1].label, "status": "待发"}
             for r in range(max((len(x) for x in lanes), default=0)) for lane in lanes if r < len(lane)]
    if not items:
        return _redirect(uid, msg="选中公司的来信都已投放过；要重发请取消勾选\"跳过已投放的\"")
    with _batch_lock:
        if BATCH and not BATCH.get("done"):
            return _redirect(uid, msg="已有一个定时投放在进行，先暂停或取消它")
        BATCH.clear()
        BATCH.update(uid=uid, mode=mode, every=every, items=items, paused=False, remaining=0.0, cancel=threading.Event(), done=False)
        threading.Thread(target=_batch_worker, args=(BATCH,), daemon=True, name="test-batch").start()
    log.info("batch_start", user=uid, companies=len(cos), total=len(items), every=every, mode=mode)
    return _redirect(uid, msg=f"已开始定时投放：{len(cos)} 家公司共 {len(items)} 封，每 {_fmt_secs(every)} 一封，预计 {_fmt_secs(every * (len(items) - 1))} 发完")


@router.post("/test/batch/ctl")
async def test_batch_ctl(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    act = f.get("act")
    if BATCH:
        if act == "pause":
            BATCH["paused"] = True
        elif act == "resume":
            BATCH["paused"] = False
        elif act == "cancel":
            BATCH["cancel"].set()
            BATCH["paused"] = False
        elif act == "clear" and BATCH.get("done"):
            BATCH.clear()
    return _redirect(int(f.get("uid") or 0))


@router.get("/test/batch/status", response_class=HTMLResponse)
def test_batch_status(req: Request):
    if not _authed(req):
        return HTMLResponse("", status_code=401)
    return HTMLResponse(_batch_html(), headers={"Cache-Control": "no-store"})


# ---------- 维护 ----------

TABLE_CN = {"users": "账号", "tokens": "登录令牌", "mailboxes": "邮箱", "folder_states": "同步位置", "jobs": "岗位",
            "notices": "通知", "events": "事项", "changes": "变更记录", "reminders": "提醒", "llm_calls": "大模型调用统计"}


@router.get("/maint", response_class=HTMLResponse)
def maint_page(req: Request, msg: str = ""):
    if (r := _guard(req)):
        return r
    sz = maintenance.sizes()
    with SessionLocal() as db:
        mbs = db.scalars(select(Mailbox).order_by(Mailbox.id)).all()
        owners = {u.id: u for u in db.scalars(select(User))}
        failed = db.scalar(select(func.count(Notice.id)).where(Notice.state == "failed"))
        due = db.scalar(select(func.count(Notice.id)).where(
            Notice.received_at < now() - dt.timedelta(days=maintenance.BODY_DAYS), Notice.body.is_not(None)))
    notice = f'<div class="card">{e(msg)}</div>' if msg else ""
    trows = "".join(f"<tr><td>{e(TABLE_CN.get(k, k))}</td><td><code>{e(k)}</code></td><td>{v}</td></tr>" for k, v in sz["tables"].items())
    baks = maintenance.list_backups()
    brows = "".join(f"<tr><td>{e(b.name)}</td><td>{_t(dt.datetime.fromtimestamp(b.stat().st_mtime, TZ))}</td>"
                    f"<td>{b.stat().st_size // 1024} KB</td></tr>" for b in baks) or "<tr><td colspan=3 class=muted>还没有备份</td></tr>"
    mrows = ""
    for m in mbs:
        u = owners.get(m.user_id)
        paused = m.state == "paused"
        btn = (f'<form method="post" action="/admin/maint/mailbox" class="inline"><input type="hidden" name="mid" value="{m.id}">'
               f'<button name="op" value="{"resume" if paused else "pause"}" class="{"" if paused else "light"}">{"恢复同步" if paused else "暂停同步"}</button></form>')
        st = '<span class="tag grey">已暂停</span>' if paused else ('<span class=ok>正常</span>' if m.state == "ok" else f'<span class=bad>{e(m.state)}</span>')
        mrows += (f"<tr><td>{m.id}</td><td>{e(_who(u))}</td><td>{e(_mask(m.address))}</td><td>{st}</td>"
                  f"<td>{e(m.last_error or '')}</td><td>{btn}</td></tr>")
    mrows = mrows or "<tr><td colspan=6 class=muted>暂无</td></tr>"
    retry_note = "（正在重新处理…）" if maintenance.retrying() else ""
    body = f"""{notice}
<div class="grid"><div class="card stat"><div class="n">{(sz['db_kb'] + sz['wal_kb']) / 1024:.1f} MB</div><div class="l">数据库（含预写日志 {sz['wal_kb'] / 1024:.1f} MB）</div></div>
<div class="card stat"><div class="n">{failed}</div><div class="l">失败排队的通知</div></div>
<div class="card stat"><div class="n">{due}</div><div class="l">原文已到期待清理</div></div></div>

<h2>失败通知</h2><div class="card"><div class="row" style="justify-content:space-between">
<span>大模型或网络故障时，通知进入失败排队，每 3 分钟自动重试，最多 6 次。故障恢复后可立即全部重新处理（不受次数上限限制）。{retry_note}</span>
<form method="post" action="/admin/maint/retry" class="inline"><button {'disabled' if not failed or maintenance.retrying() else ''}>重新处理 {failed} 条</button></form></div></div>

<h2>按期清理与备份</h2><div class="card">
<p>每天 03:30 自动执行：招聘通知原文保存 {maintenance.BODY_DAYS} 天，到期只留抽取结果；大模型调用统计保存 {maintenance.STATS_DAYS} 天；运行日志保存 30 天（按天轮转）；
随后备份数据库，保留最近 {maintenance.KEEP_BACKUPS} 份，并把预写日志合并回主文件。</p>
<form method="post" action="/admin/maint/run" class="inline"><button name="op" value="cleanup" class="light">立即清理</button>
<button name="op" value="backup" class="light">立即备份</button></form></div>
<table><tr><th>备份文件</th><th>时间</th><th>大小</th></tr>{brows}</table>
<p class="note">备份在服务器 data/backups/，权限 600，不能从网页下载。恢复时停服务，用备份文件替换 data/yingyue.db 后再启动。</p>

<h2>邮箱同步</h2><table><tr><th>#</th><th>账号</th><th>邮箱</th><th>状态</th><th>最近错误</th><th>操作</th></tr>{mrows}</table>
<p class="note">某个邮箱持续报错（如授权码失效）时可先暂停，避免反复重连；学生重新绑定或恢复后继续同步。暂停期间不发邮件提醒到该邮箱。</p>

<h2>各表行数</h2><table><tr><th>内容</th><th>表</th><th>行数</th></tr>{trows}</table>
<p class="note">管理端不提供直接改表：修改须经工作流与工具层，才能同步重排提醒、重查冲突并留下变更记录；学生数据由学生在 App 内删除。</p>"""
    return _page("维护", body, active="maint")


def _mredirect(msg: str) -> RedirectResponse:
    return RedirectResponse("/admin/maint?" + urllib.parse.urlencode({"msg": msg}), status_code=303)


@router.post("/maint/retry")
def maint_retry(req: Request):
    if (r := _guard(req)):
        return r
    n = maintenance.retry_failed_async()
    log.info("admin_retry", count=n)
    return _mredirect("已有重处理在进行" if n < 0 else f"已开始重新处理 {n} 条失败通知，稍后刷新查看")


@router.post("/maint/run")
async def maint_run(req: Request):
    if (r := _guard(req)):
        return r
    op = (await _form(req)).get("op")
    if op == "cleanup":
        c = maintenance.cleanup()
        return _mredirect(f"清理完成：置空到期原文 {c['bodies']} 条，删除过期调用统计 {c['llm_calls']} 条")
    if op == "backup":
        b = maintenance.backup()
        return _mredirect(f"已备份为 {b.name}" if b else "当前数据库不是本地 SQLite 文件，未备份")
    return _mredirect("未知操作")


@router.post("/maint/mailbox")
async def maint_mailbox(req: Request):
    if (r := _guard(req)):
        return r
    f = await _form(req)
    with SessionLocal() as db:
        mb = db.get(Mailbox, int(f.get("mid") or 0))
        if mb is None:
            return _mredirect("邮箱不存在")
        mid = mb.id
        if f.get("op") == "pause":
            mb.state, mb.last_error = "paused", "管理端暂停"
            db.commit()
            mailsync.manager.stop(mid)
            log.info("mailbox_paused", mailbox=mid)
            return _mredirect(f"已暂停邮箱 #{mid} 的同步")
        mb.state, mb.last_error = "ok", None
        db.commit()
    mailsync.manager.ensure(mid)
    log.info("mailbox_resumed", mailbox=mid)
    return _mredirect(f"已恢复邮箱 #{mid} 的同步")


# ---------- 智能体运行与轨迹回放 ----------

RUN_TAG = {"queued": ("排队", "grey"), "running": ("运行中", ""), "waiting": ("等学生", "amber"), "done": ("完成", ""),
           "stopped": ("已停止", "red"), "failed": ("出错", "red")}
TRIGGER_CN = {"conflict": "冲突", "cancel": "取消解读", "followup": "跟进超时", "deadline": "截止临近", "help": "学生求助"}


# ---------- 告警与每日运维摘要 ----------

@router.get("/alerts", response_class=HTMLResponse)
def alerts_page(req: Request, msg: str = "", d: int = 0):
    if (r := _guard(req)):
        return r
    cur = now()
    with SessionLocal() as db:
        active = db.scalars(select(Alert).where(Alert.resolved_at.is_(None)).order_by(Alert.first_at)).all()
        recent = db.scalars(select(Alert).where(Alert.resolved_at.is_not(None),
                                                Alert.first_at >= cur - dt.timedelta(days=7))
                            .order_by(Alert.first_at.desc()).limit(100)).all()
        digests = db.scalars(select(OpsDigest).order_by(OpsDigest.id.desc()).limit(14)).all()
    lab = lambda a: e(alerts.KIND_LABEL.get(a.kind, a.kind))  # noqa: E731
    act = "".join(f"<tr><td><span class='tag red'>{lab(a)}</span></td><td>{e(a.message)}</td><td>{_t(a.first_at)}</td>"
                  f"<td>{_t(a.last_at)}</td></tr>" for a in active) or "<tr><td colspan=4 class=ok>一切正常</td></tr>"
    hist = "".join(f"<tr><td><span class='tag grey'>{lab(a)}</span></td><td>{e(a.message)}</td><td>{_t(a.first_at)}</td>"
                   f"<td>{_t(a.resolved_at)}</td></tr>" for a in recent) or "<tr><td colspan=4 class=muted>暂无</td></tr>"
    sel = next((x for x in digests if x.id == d), digests[0] if digests else None)
    dlist = " ".join(f'<a class="btn {"" if sel and x.id == sel.id else "light"}" href="/admin/alerts?d={x.id}">'
                     f'{_t(x.at)[:5]}{" ✉" if x.emailed else ""}</a>' for x in digests)
    to = config.get("ADMIN_ALERT_EMAIL")
    note = (f"新告警和每日摘要同时发到 {e(_mask(to))}。" if to
            else "未设置 ADMIN_ALERT_EMAIL：告警和摘要只在本页查看、写入日志。")
    tip = f'<p class="ok">{e(msg)}</p>' if msg else ""
    body = f"""{tip}<p class="note">每 5 分钟自动检查一次，同一问题未恢复前只记一条，恢复后自动关闭；每天 08:30 生成运维摘要。{note}
内容只含统计与元数据，不含通知内容。</p>
<form method="post" action="/admin/alerts/run" class="row"><button name="op" value="check" class="light">立即检查</button>
<button name="op" value="digest" class="light">立即生成摘要</button></form>
<h2>未恢复（{len(active)}）</h2><table><tr><th>类型</th><th>情况</th><th>开始</th><th>最近一次</th></tr>{act}</table>
<h2>近 7 天已恢复</h2><table><tr><th>类型</th><th>情况</th><th>开始</th><th>恢复</th></tr>{hist}</table>
<h2>每日运维摘要</h2><div class="row">{dlist or '<span class=muted>还没有摘要</span>'}</div>
{f"<pre>{e(sel.text)}</pre>" if sel else ""}"""
    return _page("告警", body, active="alerts")


@router.post("/alerts/run")
async def alerts_run(req: Request):
    if (r := _guard(req)):
        return r
    op = (await _form(req)).get("op")
    with SessionLocal() as db:
        if op == "digest":
            dg = alerts.daily_digest(db)
            return RedirectResponse(f"/admin/alerts?d={dg.id}&msg=" + urllib.parse.quote("已生成摘要"), status_code=303)
        new = alerts.check(db)
    return RedirectResponse("/admin/alerts?msg=" + urllib.parse.quote(f"检查完成，新告警 {len(new)} 项"), status_code=303)


@router.get("/agents", response_class=HTMLResponse)
def agents(req: Request):
    if (r := _guard(req)):
        return r
    with SessionLocal() as db:
        owners = {u.id: u for u in db.scalars(select(User))}
        runs = db.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(150)).all()
        blocked = dict(db.execute(select(AgentStep.run_id, func.count()).where(AgentStep.blocked.is_not(None))
                                  .group_by(AgentStep.run_id)).all())
        cards = dict(db.execute(select(Card.state, func.count()).group_by(Card.state)).all())
    tr = ""
    for x in runs:
        u = owners.get(x.user_id)
        t, c = RUN_TAG.get(x.state, (x.state, "grey"))
        tr += (f"<tr><td><a href='/admin/agents/{x.id}'>{x.id}</a></td><td>{_t(x.created_at)}</td>"
               f"<td>{e(_who(u))}{' <span class=tag>测试</span>' if u and u.is_test else ''}</td>"
               f"<td>{TRIGGER_CN.get(x.trigger, e(x.trigger))}</td><td><span class='tag {c}'>{t}</span></td>"
               f"<td>{x.rounds}</td><td>{x.tool_calls}</td><td>{x.tokens}</td>"
               f"<td>{'<span class=bad>' + str(blocked[x.id]) + '</span>' if blocked.get(x.id) else ''}</td>"
               f"<td>{e(x.stop_reason or '')}</td></tr>")
    cs = " · ".join(f"{k} {v}" for k, v in cards.items()) or "暂无"
    body = f"""<p class="muted">卡片：{e(cs)}。每段连续运行上限：8 轮、12 次工具调用、60 秒、2 万 token。</p>
<table><tr><th>#</th><th>唤起时间</th><th>账号</th><th>原因</th><th>状态</th><th>轮数</th><th>工具调用</th><th>token</th><th>被拦截</th><th>结束原因</th></tr>
{tr or '<tr><td colspan=10 class=muted>暂无</td></tr>'}</table>"""
    return _page("智能体运行", body, active="agents")


@router.get("/agents/{rid}", response_class=HTMLResponse)
def agent_detail(req: Request, rid: int):
    if (r := _guard(req)):
        return r
    with SessionLocal() as db:
        x = db.get(AgentRun, rid)
        if x is None:
            return _page("不存在", "", active="agents")
        u = db.get(User, x.user_id)
        steps = db.scalars(select(AgentStep).where(AgentStep.run_id == rid).order_by(AgentStep.seq)).all()
        cards = db.scalars(select(Card).where(Card.run_id == rid).order_by(Card.id)).all()
    vis = bool(u and u.is_test)
    rows = ""
    for st in steps:
        c = st.content or {}
        if st.kind == "model":
            calls = ", ".join(e(k["name"]) for k in c.get("calls", []))
            detail = (f"<pre>{e(c.get('text') or '')}</pre>" if vis and c.get("text") else "") + (f"调用：<b>{calls}</b>" if calls else "（结束）")
        elif st.kind == "tool":
            detail = (f"参数 <code>{e(c.get('args') or '')}</code><pre>{e(json.dumps(c.get('result'), ensure_ascii=False, indent=1)[:3000])}</pre>"
                      if vis else f"参数字段：{e(', '.join(json.loads(c.get('args') or '{}').keys()) if (c.get('args') or '').startswith('{') else '')}")
        else:
            detail = f"<pre>{e((c.get('text') or '')[:4000])}</pre>" if vis else '<span class="muted">（内容不显示）</span>'
        who = {"model": "模型", "tool": "工具", "student": "学生", "system": "上下文"}.get(st.kind, st.kind)
        rows += (f"<tr><td>{st.seq}</td><td>{who}</td><td>{e(st.name or '')}</td><td>{st.ms}</td>"
                 f"<td>{('<span class=bad>拦截：' + e(st.blocked) + '</span><br>') if st.blocked else ''}{detail}</td></tr>")
    crow = "".join(f"<tr><td>{c.id}</td><td>{e(c.kind)}</td><td>{e(c.title) if vis else ''}</td><td>{e(c.state)}</td>"
                   f"<td>{e(json.dumps(c.answer, ensure_ascii=False)) if vis and c.answer else ''}</td><td>{e(c.result or '')}</td></tr>" for c in cards)
    t, cl = RUN_TAG.get(x.state, (x.state, "grey"))
    body = f"""<p class="muted">账号 {e(_who(u))}{'（测试账号）' if vis else '（真实学生：只显示过程，不显示内容）'} ·
原因 {TRIGGER_CN.get(x.trigger, e(x.trigger))} · 事项 {e(', '.join(map(str, x.event_ids or [])))} · 状态 <span class='tag {cl}'>{t}</span>
 · {x.rounds} 轮 / {x.tool_calls} 次工具 / {x.tokens} token · 追踪编号 <a href="/admin/notices?q={e(x.trace_id)}"><code>{e(x.trace_id)}</code></a></p>
{f'<div class="card"><b>结论</b><pre>{e(x.summary or "")}</pre></div>' if vis and x.state == "done" else ''}
<h2>卡片</h2><table><tr><th>#</th><th>类型</th><th>标题</th><th>状态</th><th>学生回应</th><th>结果</th></tr>{crow or '<tr><td colspan=6 class=muted>无</td></tr>'}</table>
<h2>轨迹回放</h2><table><tr><th style="width:40px">#</th><th style="width:60px">角色</th><th style="width:150px">名称</th><th style="width:60px">毫秒</th><th>内容</th></tr>{rows}</table>"""
    return _page(f"智能体运行 #{x.id}", body, active="agents")

