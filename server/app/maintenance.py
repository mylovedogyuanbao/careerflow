"""数据维护（02 §2.3.9、§2.4.6）：按期清理、每日备份、失败通知重处理、库容量统计。

- 招聘通知原文保存 180 天，到期只留抽取结果（正文置空）；大模型调用统计、已恢复的告警与运维摘要保存 90 天；运行日志 30 天由日志轮转负责。
- 备份用 SQLite 在线备份接口，写到 data/backups/，保留最近 7 份；备份文件与数据同受服务器访问控制。
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
from pathlib import Path

from sqlalchemy import func, select, update

from . import config, logutil, pipeline
from .models import Alert, Base, LlmCall, Notice, OpsDigest, SessionLocal, now

log = logutil.get("maint")
BODY_DAYS = 180
STATS_DAYS = 90
KEEP_BACKUPS = 7
BACKUP_DIR = config.DATA_DIR / "backups"
_retry_lock = threading.Lock()


def _db_file() -> Path | None:
    url = config.DB_URL
    return Path(url.removeprefix("sqlite:///")) if url.startswith("sqlite:///") else None


def cleanup() -> dict:
    """到期清理；返回各项清理条数。"""
    cur = now()
    with SessionLocal() as db:
        bodies = db.execute(update(Notice).where(Notice.received_at < cur - dt.timedelta(days=BODY_DAYS),
                                                 Notice.body.is_not(None)).values(body=None)).rowcount
        calls = db.query(LlmCall).filter(LlmCall.at < cur - dt.timedelta(days=STATS_DAYS)).delete()
        old = cur - dt.timedelta(days=STATS_DAYS)  # 已恢复的告警与运维摘要同样保存 90 天
        db.query(Alert).filter(Alert.resolved_at.is_not(None), Alert.resolved_at < old).delete()
        db.query(OpsDigest).filter(OpsDigest.at < old).delete()
        db.commit()
    log.info("cleanup", bodies=bodies, llm_calls=calls)
    return {"bodies": bodies, "llm_calls": calls}


def backup() -> Path | None:
    src = _db_file()
    if src is None or not src.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    out = BACKUP_DIR / f"yingyue-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    with sqlite3.connect(src) as s, sqlite3.connect(out) as d:
        s.backup(d)
    out.chmod(0o600)
    for old in list_backups()[KEEP_BACKUPS:]:
        old.unlink(missing_ok=True)
    log.info("backup", file=out.name, kb=out.stat().st_size // 1024)
    return out


def list_backups() -> list[Path]:
    if not BACKUP_DIR.exists():
        return []
    return sorted(BACKUP_DIR.glob("yingyue-*.db"), key=lambda p: p.name, reverse=True)


def checkpoint() -> None:
    """把预写日志合并回主文件并截断（凌晨低峰执行；有读写占用时 SQLite 会自动放弃本次截断）。"""
    f = _db_file()
    if f and f.exists():
        with sqlite3.connect(f, timeout=10) as s:
            s.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def daily() -> None:
    try:
        cleanup()
    finally:
        backup()
        checkpoint()


def retry_failed_async() -> int:
    """后台线程重新处理所有失败排队的通知（不受自动重试次数上限限制）；返回条数，已在进行时返回 -1。"""
    if not _retry_lock.acquire(blocking=False):
        return -1
    with SessionLocal() as db:
        ids = list(db.scalars(select(Notice.id).where(Notice.state == "failed")))

    def run():
        try:
            for nid in ids:
                with SessionLocal() as db:
                    n = db.get(Notice, nid)
                    if n is not None and n.state == "failed":
                        n.attempts = 0
                        pipeline.process(db, n)
            log.info("retry_done", count=len(ids))
        finally:
            _retry_lock.release()

    threading.Thread(target=run, daemon=True, name="retry-failed").start()
    return len(ids)


def retrying() -> bool:
    return _retry_lock.locked()


def sizes() -> dict:
    f = _db_file()
    out = {"db_kb": f.stat().st_size // 1024 if f and f.exists() else 0,
           "wal_kb": 0, "tables": {}}
    if f:
        wal = f.with_name(f.name + "-wal")
        out["wal_kb"] = wal.stat().st_size // 1024 if wal.exists() else 0
    with SessionLocal() as db:
        for t in Base.metadata.sorted_tables:
            out["tables"][t.name] = db.scalar(select(func.count()).select_from(t))
    return out

