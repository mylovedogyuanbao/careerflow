"""运行日志（02 §2.4.4）：单行 JSON、带追踪编号；不写正文、主题、授权码，邮箱地址只留首字符与域名。"""

from __future__ import annotations

import contextvars
import datetime as dt
import json
import logging
import logging.handlers
import re
import secrets

from . import config

trace_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace", default="-")

_EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def mask_text(s: str) -> str:
    return _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", s)


def new_trace() -> str:
    t = secrets.token_hex(6)
    trace_var.set(t)
    return t


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {
            "ts": dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "level": r.levelname,
            "mod": r.name.removeprefix("yy."),
            "trace": getattr(r, "trace", None) or trace_var.get(),
            "event": mask_text(r.getMessage()),
        }
        for k, v in (getattr(r, "fields", None) or {}).items():
            d[k] = mask_text(v) if isinstance(v, str) else v
        if r.exc_info:
            d["exc"] = mask_text(self.formatException(r.exc_info))
        return json.dumps(d, ensure_ascii=False, default=str)


def setup() -> None:
    root = logging.getLogger("yy")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.TimedRotatingFileHandler(config.LOG_DIR / "yingyue.log", when="midnight",
                                                   backupCount=30, encoding="utf-8")
    fh.setFormatter(JsonFormatter())
    sh = logging.StreamHandler()
    sh.setFormatter(JsonFormatter())
    root.addHandler(fh)
    root.addHandler(sh)


def get(name: str) -> logging.LoggerAdapter:
    return _Adapter(logging.getLogger(f"yy.{name}"), {})


class _Adapter(logging.LoggerAdapter):
    """log.info("事件名", 字段=值, ...)"""

    def _log2(self, _lv, _msg, _args, exc_info=None, **fields):
        self.logger.log(_lv, _msg, *_args, exc_info=exc_info, extra={"fields": fields})

    def info(self, msg, *args, **kw):
        self._log2(logging.INFO, msg, args, **kw)

    def warning(self, msg, *args, **kw):
        self._log2(logging.WARNING, msg, args, **kw)

    def error(self, msg, *args, **kw):
        self._log2(logging.ERROR, msg, args, **kw)

    def exception(self, msg, *args, **kw):
        self._log2(logging.ERROR, msg, args, exc_info=True, **kw)
