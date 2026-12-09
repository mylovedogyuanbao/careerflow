"""账号：邮箱注册与找回密码的验证码、登录失败限制。

- 验证码 6 位数字，只存摘要；10 分钟有效，最多试 5 次；同一邮箱 60 秒内只发一次、每天最多 10 次。
- 验证码邮件由系统发件箱发出（.env 的 SYS_MAIL_*；未配置时退回 TEST_SENDER_*）。
- 开发调试时设 YY_AUTH_DEV=1：不发邮件，验证码写入日志并在接口返回里给出（正式环境不得开启）。
- 登录：同一账号 15 分钟内失败 5 次即暂时锁定。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets
import smtplib
import threading
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import config, logutil
from .models import EmailCode, now

log = logutil.get("accounts")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
CODE_TTL = dt.timedelta(minutes=10)
COOLDOWN = dt.timedelta(seconds=60)
DAILY_MAX = 10
MAX_TRIES = 5


class AccountError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def norm_email(s: str) -> str:
    s = (s or "").strip().lower()
    if not EMAIL_RE.match(s):
        raise AccountError("BAD_EMAIL", "邮箱地址格式不对")
    return s


def dev_mode() -> bool:
    return config.get("YY_AUTH_DEV", "0") == "1"


def _digest(email: str, purpose: str, code: str) -> str:
    return hashlib.sha256(f"{email}|{purpose}|{code}".encode()).hexdigest()


def _sender() -> tuple[str, str, str, int] | None:
    for p in ("SYS_MAIL", "TEST_SENDER"):
        addr, code, host = config.get(f"{p}_ADDRESS"), config.get(f"{p}_AUTH_CODE"), config.get(f"{p}_SMTP_HOST")
        if addr and code and host:
            return addr, code, host, int(config.get(f"{p}_SMTP_PORT", "465"))
    return None


def can_send() -> bool:
    return dev_mode() or _sender() is not None


def _send(email: str, purpose: str, code: str) -> None:
    addr, auth, host, port = _sender()
    what = "注册应约账号" if purpose == "register" else "重置应约密码"
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = f"应约 <{addr}>", email, f"【应约】验证码 {code}"
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=addr.split("@")[1])
    m["X-Yingyue"] = "auth-code"
    m.set_content(f"你正在{what}，验证码：{code}\n\n10 分钟内有效。如果不是你本人操作，请忽略这封邮件。\n\n——应约")
    with smtplib.SMTP_SSL(host, port, timeout=30) as s:
        s.login(addr, auth)
        s.send_message(m)


def send_code(db: Session, email: str, purpose: str) -> str | None:
    """发送验证码；开发模式下返回验证码本身，否则返回 None。"""
    cur = now()
    last = db.scalars(select(EmailCode).where(EmailCode.email == email, EmailCode.purpose == purpose)
                      .order_by(EmailCode.id.desc())).first()
    if last is not None and cur - last.created_at < COOLDOWN:
        left = int((COOLDOWN - (cur - last.created_at)).total_seconds()) + 1
        raise AccountError("TOO_FREQUENT", f"验证码已发送，请 {left} 秒后再试", 429)
    today = db.scalar(select(func.count()).select_from(EmailCode).where(
        EmailCode.email == email, EmailCode.created_at > cur - dt.timedelta(days=1)))
    if today >= DAILY_MAX:
        raise AccountError("TOO_MANY", "今天发送次数太多，请明天再试", 429)
    if not can_send():
        raise AccountError("MAIL_UNAVAILABLE", "验证码邮件服务暂未配置，请联系管理员", 503)
    code = f"{secrets.randbelow(1_000_000):06d}"
    for old in db.scalars(select(EmailCode).where(EmailCode.email == email, EmailCode.purpose == purpose,
                                                  EmailCode.used.is_(False))):
        old.used = True  # 新验证码发出后，旧的作废
    db.add(EmailCode(email=email, purpose=purpose, digest=_digest(email, purpose, code), expires_at=cur + CODE_TTL))
    db.commit()
    if dev_mode():
        log.info("auth_code_dev", email=email, purpose=purpose, code=code)
        return code
    try:
        _send(email, purpose, code)
    except Exception as e:  # noqa: BLE001
        log.warning("auth_code_send_failed", error=type(e).__name__)
        raise AccountError("SEND_FAILED", "验证码邮件发送失败，请确认邮箱地址或稍后再试", 502) from e
    log.info("auth_code_sent", email=email, purpose=purpose)
    return None


def check_code(db: Session, email: str, purpose: str, code: str) -> None:
    """校验并作废验证码；不对时计一次尝试。"""
    rec = db.scalars(select(EmailCode).where(EmailCode.email == email, EmailCode.purpose == purpose,
                                             EmailCode.used.is_(False)).order_by(EmailCode.id.desc())).first()
    if rec is None or rec.expires_at < now():
        raise AccountError("CODE_EXPIRED", "验证码已失效，请重新获取")
    if rec.tries >= MAX_TRIES:
        rec.used = True
        db.commit()
        raise AccountError("CODE_LOCKED", "验证码错误次数过多，请重新获取")
    if not secrets.compare_digest(rec.digest, _digest(email, purpose, (code or "").strip())):
        rec.tries += 1
        db.commit()
        raise AccountError("CODE_WRONG", f"验证码不对，还可以再试 {MAX_TRIES - rec.tries} 次")
    rec.used = True


# ---------- 登录失败限制（进程内） ----------

_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()
FAIL_WINDOW, FAIL_MAX = 15 * 60, 5


def check_locked(account: str) -> None:
    with _fails_lock:
        ts = [t for t in _fails.get(account, []) if time.time() - t < FAIL_WINDOW]
        _fails[account] = ts
        if len(ts) >= FAIL_MAX:
            left = int((FAIL_WINDOW - (time.time() - ts[0])) / 60) + 1
            raise AccountError("LOCKED", f"密码错误次数过多，请 {left} 分钟后再试，或用「忘记密码」重置", 429)


def record_fail(account: str) -> None:
    with _fails_lock:
        _fails.setdefault(account, []).append(time.time())


def clear_fails(account: str) -> None:
    with _fails_lock:
        _fails.pop(account, None)
