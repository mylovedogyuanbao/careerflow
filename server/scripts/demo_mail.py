"""命令行寄送演示来信：与管理端"测试管理"共用 app/testkit.py 的剧本（虚构公司、域名带 -sim、带 X-Yingyue-Demo 信头）。

用法（在 server/ 下）：
    .venv/bin/python -m scripts.demo_mail list
    .venv/bin/python -m scripts.demo_mail send main 1 2 3     # 寄出 main 剧本第 1～3 封
    .venv/bin/python -m scripts.demo_mail send edge all
发件、收件邮箱读 预研/.env 的 MAIL_163_*（发件）与 MAIL_QQ_*（收件），可用 --from / --to 指定 163 / QQ / EDU。
日常测试更推荐用管理端（/admin/test）：可直接注入并自动核对结果。
"""

from __future__ import annotations

import argparse
import smtplib
import sys
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from app import testkit

ENV = Path(__file__).resolve().parents[2] / "预研" / ".env"


def load_env() -> dict[str, str]:
    env = {}
    for line in ENV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    return env


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "send"])
    ap.add_argument("scenario", nargs="?", default="main")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--from", dest="src", default="163")
    ap.add_argument("--to", dest="dst", default="QQ")
    ap.add_argument("--gap", type=float, default=20, help="两封之间间隔秒数")
    a = ap.parse_args()
    if a.cmd == "list":
        for sc in testkit.SCENARIOS:
            print(f"[{sc.key}] {sc.title}")
            for i, st in enumerate(sc.steps, 1):
                print(f"  {i}. {st.subject}  —— {st.note}")
        return
    sc = testkit.scenario(a.scenario)
    ids = range(1, len(sc.steps) + 1) if (not a.ids or a.ids == ["all"]) else [int(x) for x in a.ids]
    env = load_env()
    src, dst = a.src.upper(), a.dst.upper()
    frm, code = env[f"MAIL_{src}_ADDRESS"], env[f"MAIL_{src}_AUTH_CODE"]
    host = env.get(f"MAIL_{src}_SMTP_HOST") or "smtp." + frm.split("@")[1]
    to = env[f"MAIL_{dst}_ADDRESS"]
    base = testkit.day(0)
    with smtplib.SMTP_SSL(host, 465, timeout=30) as s:
        s.login(frm, code)
        for k, i in enumerate(ids):
            st = sc.steps[i - 1]
            m = EmailMessage()
            m["From"], m["To"], m["Subject"] = frm, to, st.subject
            m["Date"] = formatdate(localtime=True)
            m["Message-ID"] = make_msgid(domain=frm.split("@")[1])
            m["X-Yingyue-Demo"] = "1"
            m.set_content(st.body(base) + testkit.DEMO_FOOTER)
            s.send_message(m)
            print(f"已寄出 {i}. {st.subject}")
            if k < len(ids) - 1:
                time.sleep(a.gap)


if __name__ == "__main__":
    sys.exit(main())
