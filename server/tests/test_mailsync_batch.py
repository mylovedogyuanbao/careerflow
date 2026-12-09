"""一轮同步到多封新信：不同发件人并行，同一发件地址按到达顺序串行。"""

from __future__ import annotations

import threading
import time

from app import mailsync, pipeline
from app.models import Notice, SessionLocal, User, init_db, now


def _notices(senders: list[str]) -> list[int]:
    init_db()
    with SessionLocal() as s:
        s.query(Notice).delete()
        s.query(User).filter(User.username == "batch").delete()
        u = User(username="batch", pw_hash="x")
        s.add(u)
        s.commit()
        ids = []
        for i, snd in enumerate(senders):
            n = Notice(user_id=u.id, source="email", sender=snd, subject=f"s{i}", body="b", received_at=now(), trace_id=f"b{i}")
            s.add(n)
            s.commit()
            ids.append(n.id)
        return ids


def test_parallel_across_senders_ordered_within(monkeypatch):
    log: list[tuple[str, int, float, float]] = []
    lock = threading.Lock()

    def fake(db, n):
        t0 = time.time()
        time.sleep(0.3)
        with lock:
            log.append((n.sender, n.id, t0, time.time()))
        n.state = "done"
        db.commit()

    monkeypatch.setattr(pipeline, "process", fake)
    ids = _notices(['"甲公司招聘" <hr@a-sim.cn>', '"乙" <hr@b-sim.cn>', '"丙" <hr@c-sim.cn>',
                    '"甲公司 HR" <HR@a-sim.cn>'])  # 同一地址换了显示名、大小写，仍算同一组
    t = time.time()
    mailsync.process_batch(ids)
    took = time.time() - t
    assert len(log) == 4
    assert took < 0.9, took  # 串行要 1.2 秒；甲组两封串行 0.6 秒，其他并行
    a = sorted([x for x in log if "a-sim" in x[0].lower()], key=lambda x: x[2])
    assert [x[1] for x in a] == [ids[0], ids[3]] and a[1][2] >= a[0][3]  # 先到的先处理完，后一封才开始
    with SessionLocal() as s:
        assert {n.state for n in s.query(Notice).filter(Notice.id.in_(ids))} == {"done"}


def test_one_failure_does_not_block_group(monkeypatch):
    seen = []

    def fake(db, n):
        seen.append(n.id)
        if n.subject == "s0":
            raise RuntimeError("boom")
        n.state = "done"
        db.commit()

    monkeypatch.setattr(pipeline, "process", fake)
    ids = _notices(["hr@a-sim.cn", "hr@a-sim.cn"])
    mailsync.process_batch(ids)
    assert seen == ids
