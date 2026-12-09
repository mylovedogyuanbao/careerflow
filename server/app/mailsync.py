"""邮箱同步（02 §2.3.1，按首周预研结论实现）。

- 登录后一律发 ID（163 必须）；文件夹只读打开（EXAMINE），取信用 BODY.PEEK，不改未读状态。
- 同步收件箱与垃圾邮件文件夹（先看 \\Junk 标注，没有再按名称）。
- 收件箱用 IDLE：服务器推来新邮件立即同步；每 2 分钟仍做一轮完整拉取（含垃圾邮件文件夹）。
  服务器不支持 IDLE 时退回 2 分钟轮询，期间每 45 秒 NOOP 保活（163 空闲 60～90 秒会被断开）。
- 断线按 10 秒起、翻倍、最长 5 分钟退避重连；按 UIDVALIDITY + UID 续传，不漏不重；以 Message-ID 去重。
- 一轮同步到的多封新信：同一发件地址的按到达顺序串行处理（改期、取消要挂回先到的那封），不同发件人之间并行，
  全部处理完再进入下一轮同步。首次绑定回溯、一次到很多封时不再逐封排队。
"""

from __future__ import annotations

import datetime as dt
import email
import email.policy
import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.utils import parseaddr, parsedate_to_datetime

from imapclient import IMAPClient
from sqlalchemy import select

from . import config, logutil, pipeline, security
from .models import FolderState, Mailbox, Notice, SessionLocal, now
from .reminders import REMINDER_SUBJECT

log = logutil.get("mail")

# 常见邮箱的服务器（学生只填地址和授权码）；高校邮箱等不在表里的按 imap.<域名> 试连
PRESETS = {
    "qq.com": ("imap.qq.com", "smtp.qq.com"), "foxmail.com": ("imap.qq.com", "smtp.qq.com"),
    "163.com": ("imap.163.com", "smtp.163.com"), "126.com": ("imap.126.com", "smtp.126.com"),
    "yeah.net": ("imap.yeah.net", "smtp.yeah.net"), "sina.com": ("imap.sina.com", "smtp.sina.com"),
    "sohu.com": ("imap.sohu.com", "smtp.sohu.com"), "139.com": ("imap.139.com", "smtp.139.com"),
    "outlook.com": ("outlook.office365.com", "smtp.office365.com"),
    "gmail.com": ("imap.gmail.com", "smtp.gmail.com"),
}
JUNK_NAMES = {"junk", "spam", "垃圾邮件", "垃圾箱", "junk e-mail", "junk email"}

# 新信处理的并行度：所有邮箱共用，避免同时压太多大模型调用与数据库写入
_proc_pool = ThreadPoolExecutor(max_workers=int(config.get("YY_PROCESS_WORKERS", "3")), thread_name_prefix="notice")


def _process_seq(ids: list[int]) -> None:
    for nid in ids:
        try:
            with SessionLocal() as db:
                n = db.get(Notice, nid)
                if n is not None and n.state == "new":
                    pipeline.process(db, n)
        except Exception:  # noqa: BLE001  一封出错不影响同组后面的信；未处理完的由定时重试补上
            log.exception("process_failed", notice=nid)


def process_batch(ids: list[int]) -> None:
    """处理一轮同步到的新信：按发件地址分组，组内按到达顺序串行，组间并行；全部处理完才返回。"""
    groups: dict[str, list[int]] = {}
    with SessionLocal() as db:
        for nid in ids:
            n = db.get(Notice, nid)
            addr = parseaddr(n.sender or "")[1].lower() if n else ""
            groups.setdefault(addr or (n.sender or "" if n else ""), []).append(nid)
    for f in [_proc_pool.submit(_process_seq, g) for g in groups.values()]:
        f.result()


def servers_for(address: str) -> tuple[str, str]:
    dom = address.rsplit("@", 1)[-1].lower()
    return PRESETS.get(dom, (f"imap.{dom}", f"smtp.{dom}"))


def connect(host: str, port: int, address: str, code: str, timeout: float = 30) -> IMAPClient:
    c = IMAPClient(host, port=port, ssl=True, timeout=timeout)
    c.login(address, code)
    try:
        c.id_({"name": "yingyue", "version": "0.1", "vendor": "yingyue"})
    except Exception:  # noqa: BLE001  不支持 ID 的服务器忽略
        pass
    return c


def find_folders(c: IMAPClient) -> dict[str, str]:
    out = {"inbox": "INBOX"}
    for flags, _d, name in c.list_folders():
        if b"\\Noselect" in flags or b"\\NoSelect" in flags:
            continue
        if b"\\Junk" in flags:
            out["junk"] = name
            break
        if name.lower() in JUNK_NAMES and "junk" not in out:
            out["junk"] = name
    return out


def test_login(address: str, code: str, imap_host: str | None = None, imap_port: int = 993) -> tuple[str, str]:
    """绑定前试连；返回 (imap_host, smtp_host)。失败抛异常。"""
    ih, sh = servers_for(address)
    ih = imap_host or ih
    c = connect(ih, imap_port, address, code)
    try:
        find_folders(c)
        c.select_folder("INBOX", readonly=True)
    finally:
        try:
            c.logout()
        except Exception:  # noqa: BLE001
            pass
    return ih, sh


# ---------- 解析 ----------

def _text_of(msg: email.message.EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        txt = part.get_content()
    except Exception:  # noqa: BLE001
        payload = part.get_payload(decode=True) or b""
        txt = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    if part.get_content_type() == "text/html":
        txt = re.sub(r"(?is)<(script|style).*?</\1>", "", txt)
        txt = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", txt)
        txt = re.sub(r"(?is)<a [^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", r"\2（\1）", txt)
        txt = html.unescape(re.sub(r"<[^>]+>", "", txt))
    txt = re.sub(r"\n\s*\n+", "\n\n", txt)
    return txt.strip()[:8000]


def parse(raw: bytes) -> dict:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    try:
        date = parsedate_to_datetime(msg["Date"]) if msg["Date"] else now()
        if date.tzinfo is None:
            date = date.replace(tzinfo=dt.timezone(dt.timedelta(hours=8)))
    except Exception:  # noqa: BLE001
        date = now()
    return {
        "message_id": (msg["Message-ID"] or "").strip() or None,
        "in_reply_to": (msg["In-Reply-To"] or "").strip() or None,
        "references": (msg["References"] or "").strip() or None,
        "sender": str(msg["From"] or "")[:250],
        "subject": str(msg["Subject"] or "")[:500],
        "body": _text_of(msg),
        "date": date,
        "is_ours": msg["X-Yingyue"] == "reminder",
        "demo": msg["X-Yingyue-Demo"] == "1",
    }


# ---------- 同步 ----------

def _sync_folder(db, c: IMAPClient, mb: Mailbox, kind: str, name: str, first: bool) -> list[int]:
    st = db.scalars(select(FolderState).where(FolderState.mailbox_id == mb.id, FolderState.folder == name)).first()
    info = c.select_folder(name, readonly=True)
    uv = info.get(b"UIDVALIDITY")
    if st is None:
        st = FolderState(mailbox_id=mb.id, folder=name, kind=kind, uidvalidity=uv, last_uid=0)
        db.add(st)
        first = True
    elif st.uidvalidity != uv:  # 服务器重建了文件夹：按日期回溯，靠 Message-ID 去重
        st.uidvalidity, st.last_uid, first = uv, 0, True
    if first:
        since = (dt.date.today() - dt.timedelta(days=config.BACKFILL_DAYS))
        uids = sorted(c.search(["SINCE", since]))[-config.BACKFILL_MAX:]
    else:
        uids = [u for u in c.search(["UID", f"{st.last_uid + 1}:*"]) if u > st.last_uid]
    created: list[int] = []
    if uids:
        for start in range(0, len(uids), 20):
            batch = uids[start:start + 20]
            for uid, data in c.fetch(batch, ["BODY.PEEK[]"]).items():
                raw = data.get(b"BODY[]")
                if not raw:
                    continue
                p = parse(raw)
                if p["is_ours"] or (p["subject"] or "").startswith(REMINDER_SUBJECT):
                    continue  # 自己发的邮件提醒
                if p["message_id"] and db.scalars(select(Notice.id).where(
                        Notice.user_id == mb.user_id, Notice.message_id == p["message_id"])).first():
                    continue  # 收件箱和垃圾邮件里各一份时只处理一次
                n = Notice(user_id=mb.user_id, mailbox_id=mb.id, source="email", folder=kind, demo=p["demo"],
                           message_id=p["message_id"], in_reply_to=p["in_reply_to"], references=p["references"],
                           sender=p["sender"], subject=p["subject"], body=p["body"], received_at=p["date"],
                           trace_id=logutil.new_trace())
                db.add(n)
                db.flush()
                created.append(n.id)
        st.last_uid = max(st.last_uid, max(uids))
    db.commit()
    if created:
        log.info("fetched", mailbox=mb.id, folder=kind, new=len(created), last_uid=st.last_uid)
    return created


class Worker(threading.Thread):
    """一个邮箱一个线程、一条连接，轮流检查收件箱和垃圾邮件。"""

    def __init__(self, mailbox_id: int):
        super().__init__(daemon=True, name=f"mail-{mailbox_id}")
        self.mid = mailbox_id
        self.stop_flag = threading.Event()
        self.kick = threading.Event()

    def run(self) -> None:
        backoff = 10
        first = True
        while not self.stop_flag.is_set():
            c = None
            try:
                with SessionLocal() as db:
                    mb = db.get(Mailbox, self.mid)
                    if mb is None or mb.state == "paused":
                        return
                    code = security.decrypt(mb.secret)
                    c = connect(mb.imap_host, mb.imap_port, mb.address, code)
                    folders = find_folders(c)
                    first = first and not db.scalars(select(FolderState).where(FolderState.mailbox_id == mb.id)).first()
                use_idle = config.IDLE_ENABLED and c.has_capability("IDLE")
                log.info("connected", mailbox=self.mid, folders=list(folders), idle=use_idle)
                backoff = 10
                while not self.stop_flag.is_set():
                    new_ids: list[int] = []
                    with SessionLocal() as db:
                        mb = db.get(Mailbox, self.mid)
                        if mb is None or mb.state == "paused":
                            return
                        for kind, name in folders.items():
                            new_ids += _sync_folder(db, c, mb, kind, name, first)
                        mb.last_sync_at, mb.state, mb.last_error = now(), "ok", None
                        db.commit()
                    first = False
                    if new_ids:
                        process_batch(new_ids)
                    if use_idle:
                        self._idle(c, folders["inbox"])
                    else:
                        self._poll_wait(c)
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {str(e)[:120]}"
                log.warning("disconnected", mailbox=self.mid, error=err, retry_s=backoff)
                with SessionLocal() as db:
                    mb = db.get(Mailbox, self.mid)
                    if mb is not None and mb.state != "paused":  # 管理端暂停时不覆盖状态
                        auth = "LOGIN" in str(e).upper() or "AUTH" in str(e).upper()
                        mb.state, mb.last_error = "error", ("登录被拒，授权码可能已失效" if auth else "连接中断，正在重试")
                        db.commit()
                self.stop_flag.wait(backoff)
                backoff = min(backoff * 2, 300)
            finally:
                if c is not None:
                    try:
                        c.logout()
                    except Exception:  # noqa: BLE001
                        pass


    def _poll_wait(self, c: IMAPClient) -> None:
        """等待下一轮，期间 NOOP 保活；收到 kick（学生下拉刷新）则立即同步。"""
        waited = 0
        while waited < config.SYNC_INTERVAL and not self.stop_flag.is_set():
            step = min(config.NOOP_INTERVAL, config.SYNC_INTERVAL - waited)
            if self.kick.wait(step):
                self.kick.clear()
                return
            waited += step
            c.noop()

    def _idle(self, c: IMAPClient, inbox: str) -> None:
        """收件箱 IDLE：服务器推来新邮件（EXISTS）立即同步；最长等一轮同步间隔，以便顺带拉取垃圾邮件文件夹。"""
        c.select_folder(inbox, readonly=True)
        c.idle()
        try:
            waited = 0
            while waited < config.SYNC_INTERVAL and not self.stop_flag.is_set():
                if self.kick.is_set():
                    self.kick.clear()
                    return
                resp = c.idle_check(timeout=5)
                waited += 5
                if any(isinstance(r, tuple) and len(r) > 1 and r[1] in (b"EXISTS", b"RECENT") for r in resp):
                    log.info("idle_push", mailbox=self.mid)
                    return
        finally:
            c.idle_done()


class Manager:
    def __init__(self):
        self.workers: dict[int, Worker] = {}
        self.lock = threading.Lock()

    def start_all(self) -> None:
        if not config.MAIL_SYNC_ENABLED:
            return
        with SessionLocal() as db:
            for mb in db.scalars(select(Mailbox).where(Mailbox.state != "paused")):
                self.ensure(mb.id)

    def ensure(self, mid: int) -> None:
        if not config.MAIL_SYNC_ENABLED:
            return
        with self.lock:
            w = self.workers.get(mid)
            if w is None or not w.is_alive():
                w = Worker(mid)
                self.workers[mid] = w
                w.start()

    def stop(self, mid: int) -> None:
        with self.lock:
            w = self.workers.pop(mid, None)
        if w:
            w.stop_flag.set()
            w.kick.set()

    def kick(self, mid: int) -> None:
        w = self.workers.get(mid)
        if w:
            w.kick.set()

    def stop_all(self) -> None:
        for mid in list(self.workers):
            self.stop(mid)


manager = Manager()
