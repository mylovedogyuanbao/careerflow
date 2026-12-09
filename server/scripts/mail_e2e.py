"""真实邮件端到端测试（测试计划 T12）：用测试发件箱把剧本来信真实寄到测试账号绑定的邮箱，
由运行中的云端服务自己同步、处理，再逐项核对结果，并记录发现延迟（寄出 → 云端收到）与处理完成时间。

在云端服务器上、与运行中的服务共用数据库执行（只读核对，不改业务数据）：
    cd ~/yingyue && .venv/bin/python -m scripts.mail_e2e --user <测试账号编号> [--companies k1,k2,...] [--out 结果.json]

- 只能投给测试账号（is_test），收件人只能是它绑定的邮箱；来信全部是虚构公司（域名带 -sim）。
- 先按顺序跑主线、边界两套剧本（每封等处理完、核对后再寄下一封，保证改期 / 取消能挂回原事项）；
  再按轮次投放公司剧本：每轮寄出每家公司的下一封，等这一轮全部处理完再核对、进入下一轮。
- 基准日期固定为开始当天，跨过零点也按同一天推算。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics
import sys
import time
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app import companies, testkit
from app.models import Notice, SessionLocal, User

TZ = ZoneInfo("Asia/Shanghai")
WAIT_S = 420  # 一封信从寄出到处理完的最长等待
DEFAULT_COMPANIES = "moyuan,luming,zhuxi,nanzhi,hanting,yuanfan,langyue,guanfu,diecui,fuxiao,jiyue"


def _max_id(db, uid: int) -> int:
    return db.scalar(select(func.max(Notice.id)).where(Notice.user_id == uid)) or 0


def _wait(uid: int, items: list[dict]) -> None:
    """等 items 里每封信都被同步到并处理完（状态不再是 new），回填通知编号与时间。"""
    deadline = time.time() + WAIT_S
    while time.time() < deadline:
        pending = [x for x in items if x.get("state") in (None, "new")]
        if not pending:
            return
        with SessionLocal() as db:
            for x in pending:
                n = db.scalars(select(Notice).where(Notice.user_id == uid, Notice.id > x["after_id"],
                                                    Notice.subject == x["subject"]).order_by(Notice.id)).first()
                if n is None:
                    continue
                x.update(notice_id=n.id, folder=n.folder, state=n.state,
                         found_s=round((n.created_at.timestamp() - x["sent_ts"]), 1))
                if n.state != "new":
                    x["done_s"] = round(time.time() - x["sent_ts"], 1)
        time.sleep(5)


def _check(uid: int, x: dict, step: testkit.Step, base: dt.date) -> None:
    if x.get("state") in (None, "new"):
        x["ok"], x["checks"] = False, [{"name": "同步与处理", "ok": False,
                                         "detail": "超时未同步到" if x.get("state") is None else "超时仍在处理"}]
        return
    with SessionLocal() as db:
        cs = step.checks(db, uid, base)
    x["checks"] = [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in cs]
    x["ok"] = all(c.ok for c in cs)


def _send(uid: int, step: testkit.Step, base: dt.date, tag: str) -> dict:
    with SessionLocal() as db:
        after = _max_id(db, uid)
        u = db.get(User, uid)
        t = time.time()
        testkit.mail(db, u, step, base)
    print(f"  寄出 {tag}：{step.subject}", flush=True)
    return {"tag": tag, "subject": step.subject, "note": step.note, "after_id": after, "sent_ts": t}


def _show(x: dict) -> None:
    mark = "通过" if x["ok"] else "失败"
    bad = [c for c in x["checks"] if not c["ok"]]
    extra = "；".join(f"{c['name']}：{c['detail']}" for c in bad)
    print(f"  [{mark}] {x['tag']} 文件夹={x.get('folder')} 状态={x.get('state')} 发现 {x.get('found_s')} 秒 "
          f"处理完 {x.get('done_s')} 秒 {extra}", flush=True)


def run(uid: int, keys: list[str]) -> dict:
    with SessionLocal() as db:
        u = db.get(User, uid)
        if u is None or not u.is_test:
            sys.exit("只能对测试账号运行")
    base = dt.datetime.now(TZ).date()
    out: dict = {"base": base.isoformat(), "started": dt.datetime.now(TZ).isoformat(timespec="seconds"), "steps": []}

    for sc in (testkit.scenario("main"), testkit.scenario("edge")):
        print(f"\n== 剧本 {sc.key}：{sc.title}", flush=True)
        for i, st in enumerate(sc.steps, 1):
            x = _send(uid, st, base, f"{sc.key}#{i}")
            _wait(uid, [x])
            _check(uid, x, st, base)
            _show(x)
            out["steps"].append(x)

    cos = [companies.company(k) for k in keys]
    rounds = max((len(c.steps) for c in cos), default=0)
    for r in range(rounds):
        batch = [(c, c.steps[r]) for c in cos if r < len(c.steps)]
        print(f"\n== 公司剧本第 {r + 1} 轮：{len(batch)} 封", flush=True)
        xs = [_send(uid, st, base, f"{c.key}#{r + 1}·{st.label}") for c, st in batch]
        _wait(uid, xs)
        for (c, st), x in zip(batch, xs):
            _check(uid, x, st, base)
            _show(x)
            out["steps"].append(x)

    steps = out["steps"]
    found = [x["found_s"] for x in steps if x.get("found_s") is not None]
    done = [x["done_s"] for x in steps if x.get("done_s") is not None]
    q = lambda xs, p: round(sorted(xs)[min(len(xs) - 1, int(p * len(xs)))], 1) if xs else None  # noqa: E731
    out["summary"] = {
        "mails": len(steps), "passed": sum(x["ok"] for x in steps),
        "checks": sum(len(x["checks"]) for x in steps), "checks_passed": sum(c["ok"] for x in steps for c in x["checks"]),
        "junk_folder": sum(1 for x in steps if x.get("folder") == "junk"),
        "found_p50": q(found, .5), "found_p90": q(found, .9), "found_max": max(found) if found else None,
        "done_p50": q(done, .5), "done_p90": q(done, .9), "done_mean": round(statistics.mean(done), 1) if done else None,
    }
    out["finished"] = dt.datetime.now(TZ).isoformat(timespec="seconds")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", type=int, required=True)
    ap.add_argument("--companies", default=DEFAULT_COMPANIES)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if not testkit.sender_configured():
        sys.exit("未配置测试发件箱 TEST_SENDER_*")
    res = run(a.user, [k for k in a.companies.split(",") if k])
    s = res["summary"]
    print(f"\n== 汇总：{s['passed']}/{s['mails']} 封全部核对通过，核对项 {s['checks_passed']}/{s['checks']}；"
          f"发现延迟 P50 {s['found_p50']} 秒 / P90 {s['found_p90']} 秒 / 最长 {s['found_max']} 秒；"
          f"寄出到处理完 P50 {s['done_p50']} 秒 / P90 {s['done_p90']} 秒；进垃圾邮件 {s['junk_folder']} 封", flush=True)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
