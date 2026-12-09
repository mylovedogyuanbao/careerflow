"""应约云端服务入口：uvicorn app.main:app"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import alerts, harness, logutil, mailsync, maintenance, pipeline, reminders
from .admin import router as admin_router
from .api import router
from .models import Notice, SessionLocal, init_db

log = logutil.get("main")


def _dispatch_job():
    with SessionLocal() as db:
        reminders.dispatch(db)


def _with_db(fn):
    with SessionLocal() as db:
        fn(db)


def _retry_job():
    """大模型失败或服务重启时未处理完的通知：重新处理（02 §2.3.10）。"""
    with SessionLocal() as db:
        ids = [n.id for n in pipeline.pending_retry(db)]
    for nid in ids:
        with SessionLocal() as db:
            n = db.get(Notice, nid)
            if n is not None and n.state in ("new", "failed"):
                pipeline.process(db, n)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logutil.setup()
    init_db()
    sched = BackgroundScheduler(timezone="Asia/Shanghai")
    sched.add_job(_dispatch_job, "interval", seconds=20, id="dispatch", max_instances=1, coalesce=True)
    sched.add_job(_retry_job, "interval", minutes=3, id="retry", max_instances=1, coalesce=True)
    sched.add_job(lambda: _with_db(reminders.daily_briefs), "interval", minutes=10, id="brief", max_instances=1)
    sched.add_job(lambda: _with_db(reminders.silence_check), "cron", hour=9, minute=5, id="silence", max_instances=1)
    sched.add_job(harness.tick, "interval", seconds=60, id="agent_tick", max_instances=1, coalesce=True)
    sched.add_job(maintenance.daily, "cron", hour=3, minute=30, id="daily", max_instances=1, coalesce=True)
    sched.add_job(alerts.check_job, "interval", minutes=5, id="alerts", max_instances=1, coalesce=True)
    sched.add_job(alerts.digest_job, "cron", hour=8, minute=30, id="digest", max_instances=1, coalesce=True)
    sched.start()
    mailsync.manager.start_all()
    log.info("started")
    yield
    mailsync.manager.stop_all()
    sched.shutdown(wait=False)


app = FastAPI(title="应约", version="0.1.0", lifespan=lifespan)
app.include_router(router)
app.include_router(admin_router)


@app.middleware("http")
async def trace_mw(request: Request, call_next):
    tr = request.headers.get("X-Trace-Id") or logutil.new_trace()
    logutil.trace_var.set(tr)
    t0 = time.time()
    try:
        resp = await call_next(request)
    except Exception:
        log.exception("unhandled", path=request.url.path)
        return JSONResponse({"code": "INTERNAL", "message": "服务出错了，请稍后再试"}, status_code=500)
    resp.headers["X-Trace-Id"] = tr
    if request.url.path != "/healthz":
        log.info("http", path=request.url.path, method=request.method, status=resp.status_code,
                 ms=int((time.time() - t0) * 1000))
    return resp


@app.exception_handler(HTTPException)
async def http_exc(_req: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "ERROR", "message": str(exc.detail)}
    return JSONResponse(detail, status_code=exc.status_code)


FIELD_CN = {"text": "内容", "image": "图片", "password": "密码", "username": "用户名", "start_at": "时间",
            "brief_hour": "简报时间", "sign_name": "署名", "url": "链接", "subject": "主题", "body": "正文",
            "address": "邮箱地址", "auth_code": "授权码", "email": "邮箱", "code": "验证码",
            "new_password": "新密码", "old_password": "原密码", "account": "邮箱", "company": "公司", "position": "岗位", "times": "时间"}


def _cn(err: dict) -> str:
    loc = [x for x in err.get("loc", []) if isinstance(x, str) and x != "body"]
    name = FIELD_CN.get(loc[-1], loc[-1]) if loc else "参数"
    t, ctx = err.get("type", ""), err.get("ctx") or {}
    if t == "missing":
        return f"缺少{name}"
    unit = "位" if loc and loc[-1] in ("password", "new_password", "old_password", "code", "auth_code") else "个字"
    if t == "string_too_short":
        return f"{name}太短（至少 {ctx.get('min_length')} {unit}）"
    if t == "string_too_long":
        return f"{name}太长（最多 {ctx.get('max_length')} {unit}）"
    if t.startswith(("datetime", "date")):
        return f"{name}格式不对，应为 2026-12-09 10:00 这样的时间"
    if t in ("less_than_equal", "greater_than_equal", "less_than", "greater_than"):
        return f"{name}超出范围"
    if t == "string_pattern_mismatch":
        return f"{name}格式不对"
    return f"{name}不符合要求"


@app.exception_handler(RequestValidationError)
async def validation_exc(_req: Request, exc: RequestValidationError):
    """参数校验失败：返回中文说明（App 直接显示 message），保留原始明细便于排查。"""
    errs = exc.errors()
    msg = "；".join(dict.fromkeys(_cn(e) for e in errs[:3])) or "参数不对"
    return JSONResponse({"code": "BAD_INPUT", "message": msg,
                         "fields": [".".join(str(x) for x in e.get("loc", [])) for e in errs[:5]]}, status_code=422)


@app.get("/healthz")
def healthz():
    return {"ok": True}
