"""端到端评测：把预研的 30 条模拟通知按收件时间顺序当作邮件送进完整工作流（真实调用大模型），
对照人工标注检查相关性、公司、环节、开始时间、确认截止、待核实，以及改期 / 取消是否挂回原事项。

运行：cd server && .venv/bin/python -m scripts.eval_notices [通知文件]
用临时数据库，不影响正式数据。
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ["YY_DATA_DIR"] = tempfile.mkdtemp(prefix="yy-eval-")
os.environ["YY_MAIL_SYNC"] = "0"

from app import logutil, pipeline  # noqa: E402
from app.models import Event, Job, Notice, SessionLocal, User, init_db  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "预研" / "llm" / "notices.json"


def fmt(t: dt.datetime | None) -> str | None:
    return t.astimezone(TZ).strftime("%Y-%m-%dT%H:%M") if t else None


def main() -> None:
    logutil.setup()
    init_db()
    data = json.loads(SRC.read_text(encoding="utf-8"))["notices"]
    data.sort(key=lambda n: n["received_at"])
    with SessionLocal() as db:
        u = User(username="eval", pw_hash="x")
        db.add(u)
        db.commit()
        uid = u.id
    rows, t_all = [], []
    for n in data:
        with SessionLocal() as db:
            no = Notice(user_id=uid, source="email", folder="junk" if n["folder"] != "INBOX" else "inbox",
                        message_id=f"<{n['id']}@sim>", sender=n["from"], subject=n["subject"], body=n["body"],
                        received_at=dt.datetime.fromisoformat(n["received_at"]), trace_id=n["id"])
            db.add(no)
            db.commit()
            t0 = time.time()
            pipeline.process(db, no)
            t_all.append(time.time() - t0)
            db.refresh(no)
            ev = db.get(Event, no.event_id) if no.event_id else None
            job = db.get(Job, no.job_id) if no.job_id else None
            rows.append((n, no, ev, job))

    checks = {"相关性": [0, 0], "公司": [0, 0], "环节": [0, 0], "开始时间": [0, 0], "确认截止": [0, 0], "待核实": [0, 0]}

    def check(name, ok):
        checks[name][1] += 1
        checks[name][0] += bool(ok)
        return "" if ok else f" ✗{name}"

    print(f"\n{'编号':<5}{'状态':<11}{'岗位':<18}{'环节':<5}{'开始':<17}{'确认截止':<17}问题")
    for n, no, ev, job in rows:
        g = n["gold"]
        bad = check("相关性", (no.state != "irrelevant") == g["relevant"])
        if g["relevant"] and no.state not in ("irrelevant", "failed"):
            ext = no.extraction or {}
            if "company" in g:
                bad += check("公司", g["company"] is None and not ext.get("company") or
                             (g["company"] and g["company"] in (ext.get("company") or "")))
            if "stage" in g:
                bad += check("环节", ext.get("stage") == g["stage"])
            res = (no.resolved or {}).get("resolved", {})
            if "start_at" in g:
                bad += check("开始时间", res.get("start_at") == g["start_at"])
            if "confirm_deadline" in g:
                bad += check("确认截止", res.get("confirm_deadline") == g["confirm_deadline"])
            if "needs_review" in g:
                bad += check("待核实", (no.state == "review") == g["needs_review"])
        label = f"{job.company[:6]}·{(job.position or '')[:8]}" if job else "-"
        print(f"{n['id']:<5}{no.state:<11}{label:<18}{(ev.stage if ev else '-'):<5}"
              f"{(fmt(ev.start_at) if ev else '-') or '-':<17}{(fmt(ev.confirm_deadline) if ev else '-') or '-':<17}{bad}")

    with SessionLocal() as db:
        jobs = db.query(Job).count()
        evs = db.query(Event).count()
        cancelled = db.query(Event).filter_by(cancelled=True).count()
        moved = db.query(Event).filter(Event.previous_start.is_not(None)).count()
        conflicts = pipeline.find_conflicts(db, uid)
    print("\n指标：")
    for k, (ok, total) in checks.items():
        print(f"  {k}：{ok}/{total}")
    t_all.sort()
    print(f"  单条处理耗时 P50 {t_all[len(t_all) // 2]:.1f} 秒，P90 {t_all[int(len(t_all) * 0.9)]:.1f} 秒，最大 {t_all[-1]:.1f} 秒")
    print(f"  岗位 {jobs} 个，事项 {evs} 个（改期挂回 {moved}，已取消 {cancelled}），当前未来冲突 {len(conflicts)} 处")
    print(f"  数据库：{os.environ['YY_DATA_DIR']}")


if __name__ == "__main__":
    main()
