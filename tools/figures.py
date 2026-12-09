"""生成《项目计划书》与各章 Markdown 引用的示意图（SVG，输出到 图/）。

所有图共用一套网格与样式：同宽的列、统一的框和字号、只走横平竖直的连线，避免自动布局造成的交叉和错位。
改图时改本文件里对应函数的坐标或文字，再运行：
    python tools/figures.py
排期图的任务清单也在本文件（GANTT），与 03-项目计划.md 的阶段表保持一致。
"""

from __future__ import annotations

import datetime as dt
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "图"

FONT = '"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif'
INK, SUB, LINE = "#1F2D3D", "#56677C", "#5A6B80"
STYLE = {  # 填充, 描边, 虚线
    "box": ("#F4F7FA", "#9DADC0", None),
    "core": ("#E4EDF7", "#2F5D8C", None),
    "tool": ("#D6E4F2", "#2F5D8C", None),
    "ext": ("#FFFFFF", "#8C9CB0", "5 3"),
}
T, S = 17, 15  # 框标题、说明与连线标注字号。图按版心宽（约 5.8 英寸）插入，画布宽 800～840 时约合 8.5 / 7.5 磅


class Fig:
    def __init__(self, w: int, h: int):
        self.w, self.h, self.parts = w, h, []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def text(self, x, y, s, size=S, color=INK, anchor="middle", weight=400, halo=False):
        h = ' paint-order="stroke" stroke="#fff" stroke-width="5" stroke-linejoin="round"' if halo else ""
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
                 f'font-weight="{weight}" dominant-baseline="central"{h}>{escape(s)}</text>')

    def frame(self, x, y, w, h, title, fill="#FAFBFC"):
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="#B9C5D3" stroke-width="1.2"/>')
        self.text(x + 12, y + 16, title, size=S, color=SUB, anchor="start", weight=600)

    def lines(self, cx, cy, title, subs=()):
        rows = [(title, T, INK, 600)] + [(s, S, SUB, 400) for s in subs]
        hs = [r[1] * 1.45 for r in rows]
        y = cy - sum(hs) / 2
        for (s, size, color, weight), lh in zip(rows, hs):
            self.text(cx, y + lh / 2, s, size=size, color=color, weight=weight)
            y += lh

    def box(self, x, y, w, h, title, *subs, kind="box"):
        fill, stroke, dash = STYLE[kind]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        sw = 1.6 if kind in ("core", "tool") else 1.2
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
        self.lines(x + w / 2, y + h / 2, title, subs)

    def cylinder(self, x, y, w, h, title, *subs):
        e = 9
        fill, stroke = "#FFFFFF", "#9DADC0"
        self.add(f'<path d="M{x},{y + e} A{w / 2},{e} 0 0 1 {x + w},{y + e} V{y + h - e} A{w / 2},{e} 0 0 1 {x},{y + h - e} Z" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>')
        self.add(f'<path d="M{x},{y + e} A{w / 2},{e} 0 0 0 {x + w},{y + e}" fill="none" stroke="{stroke}" stroke-width="1.2"/>')
        self.lines(x + w / 2, y + h / 2 + e / 2, title, subs)

    def arrow(self, pts, label=None, at=None, anchor="middle", dashed=False, both=False, color=LINE):
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        start = ' marker-start="url(#ah)"' if both else ""
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.4"{dash}{start} marker-end="url(#ah)"/>')
        if label:
            self.text(*at, label, anchor=anchor, color=INK, halo=True)

    def svg(self) -> str:
        defs = ('<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,1 L9,5 L0,9 Z" fill="{LINE}"/></marker></defs>')
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                f'font-family=\'{FONT}\'>{defs}<rect width="100%" height="100%" fill="#fff"/>' + "".join(self.parts) + "</svg>")

    def save(self, name: str) -> Path:
        OUT.mkdir(exist_ok=True)
        p = OUT / f"{name}.svg"
        p.write_text(self.svg(), encoding="utf-8")
        return p


# ---------- 图 1-1 系统工作流程概览 ----------

def overview() -> Fig:
    f = Fig(840, 544)
    X, W = [72, 334, 596], 234  # 三列左边、列宽
    R = [(16, 64), (132, 80), (262, 48), (356, 64), (472, 56)]  # 各行（顶部, 高）
    for (y, h), name in zip(R, ["输入", "处理", "工具", "结果", "触达"]):
        f.add(f'<rect x="10" y="{y}" width="48" height="{h}" rx="6" fill="#EEF2F6"/>')
        f.text(34, y + h / 2, name, color=SUB, weight=600)
    cx = [x + W / 2 for x in X]
    top = [y for y, _ in R]
    bot = [y + h for y, h in R]
    f.box(X[0], top[0], W, 64, "邮箱", "收件箱 + 垃圾邮件")
    f.box(X[1], top[0], W, 64, "分享导入", "短信 · 截图 · 一句话录入")
    f.box(X[2], top[0], W, 64, "学生求助")
    f.box(X[0], top[1], X[1] + W - X[0], 80, "云端工作流", "相关性判断 · 提取 · 校验 · 归并 · 冲突检查", kind="core")
    f.box(X[2], top[1], W, 80, "智能体", "运行于 Harness", "冲突、改期、取消、久无回音", kind="core")
    f.box(X[0], top[2], X[2] + W - X[0], 48, "共享工具层", kind="tool")
    f.box(X[0], top[3], W, 64, "进度线 · App 内日历")
    f.box(X[1], top[3], W, 64, "执行", "发送邮件 · 提醒")
    f.box(X[2], top[3], W, 64, "确认卡片", "学生同意后才执行")
    f.box(X[0], top[4], W, 56, "手机提醒通知")

    def down(i, r, label=None, dashed=False):
        f.arrow([(cx[i], bot[r]), (cx[i], top[r + 1])], label, (cx[i] + 8, (bot[r] + top[r + 1]) / 2), anchor="start", dashed=dashed)

    down(0, 0, "招聘相关邮件")
    down(1, 0, "学生主动导入")
    down(2, 0)
    f.arrow([(X[1] + W, top[1] + 40), (X[2], top[1] + 40)])
    down(0, 1, "按固定顺序调用", dashed=True)
    down(2, 1, "自主选择调用", dashed=True)
    down(0, 2, "更新岗位与事项")
    down(2, 2, "提出方案")
    f.arrow([(X[2], top[3] + 32), (X[1] + W, top[3] + 32)])
    f.arrow([(X[1], top[3] + 32), (X[0] + W, top[3] + 32)])
    down(0, 3, "到点经 OPPO 推送")
    return f


# ---------- 图 2-1 系统架构 ----------

def architecture() -> Fig:
    f = Fig(840, 712)
    CW, G = 186, 20
    X = [18 + i * (CW + G) for i in range(4)]  # 四列左边：18, 224, 430, 636
    cx = [x + CW / 2 for x in X]
    # 顶部：管理端与手机端
    f.frame(X[1] - 12, 6, X[3] + CW + 12 - (X[1] - 12), 118, "手机端 App")
    f.box(X[0], 38, CW, 70, "网页管理端", "开发与测试用", kind="ext")
    f.box(X[1], 38, CW, 70, "分享导入", "短信 · 截图 · 一句话")
    f.box(X[2], 38, CW, 70, "内置浏览器", "学生自行打开链接")
    f.box(X[3], 38, CW, 70, "进度线 · 日历 · 卡片", "每日简报 · 提醒通知")
    # 云端
    f.frame(6, 160, 828, 434, "云端")
    f.box(X[0], 188, X[3] + CW - X[0], 52, "业务服务")
    f.frame(X[1] - 12, 272, 2 * CW + G + 24, 208, "智能层", fill="#F3F6FA")
    f.box(X[0], 302, CW, 80, "邮箱同步", "收件箱 + 垃圾邮件", "发信")
    f.box(X[1], 302, CW, 80, "工作流", "判断 · 抽取 · 校验", "归并 · 冲突检查", kind="core")
    f.box(X[2], 302, CW, 80, "Harness", "智能体运行框架", "事件或定时触发", kind="core")
    f.box(X[3], 302, CW, 80, "定时任务", "提醒下发 · 沉默检查", "跟进计时 · 简报")
    f.box(X[1], 424, 2 * CW + G, 42, "共享工具层", kind="tool")
    mid = X[1] + CW + G / 2
    f.cylinder(mid - 120, 506, 240, 70, "SQLite", "岗位 · 事项 · 通知 · 轨迹")
    # 外部
    f.box(X[0], 624, CW, 70, "邮箱服务器", "IMAP · SMTP", kind="ext")
    f.box(X[3], 620, CW, 80, "大模型", "deepseek-flash", "DeepSeek 开放平台", kind="ext")
    # 顶部 ↔ 业务服务
    for i, label in enumerate(["统计 · 追踪 · 模拟来信", "上传导入内容", "学生同意后上传页面文字"]):
        f.arrow([(cx[i], 108), (cx[i], 188)], label, (cx[i] + 8, 148), anchor="start")
    f.arrow([(cx[3], 188), (cx[3], 108)], "拉取 · 推送", (cx[3] + 8, 148), anchor="start")
    # 云端内部
    f.arrow([(cx[1], 240), (cx[1], 302)], "导入内容", (cx[1] + 8, 256), anchor="start")
    f.arrow([(cx[3], 302), (cx[3], 240)], "到点经 OPPO 推送", (cx[3] - 8, 256), anchor="end")
    f.arrow([(X[0] + CW, 342), (X[1], 342)])
    f.arrow([(X[1] + CW, 342), (X[2], 342)])
    f.arrow([(X[3], 342), (X[2] + CW, 342)])
    f.arrow([(cx[1], 382), (cx[1], 424)], "按固定顺序调用", (cx[1] + 8, 403), anchor="start", dashed=True)
    f.arrow([(cx[2], 382), (cx[2], 424)], "自主选择调用", (cx[2] + 8, 403), anchor="start", dashed=True)
    f.arrow([(mid, 466), (mid, 506)])
    # 云端 ↔ 外部
    f.arrow([(cx[0], 382), (cx[0], 624)], "收信 · 发信", (cx[0] + 8, 503), anchor="start", both=True)
    f.arrow([(X[2] + CW + 12, 452), (cx[3], 452), (cx[3], 620)], "抽取 · 推理", (cx[3] + 8, 540), anchor="start", both=True)
    return f


# ---------- 图 2-2 面试邀请的处理时序 ----------

def sequence() -> Fig:
    names = [("邮箱服务器",), ("云端工作流",), ("大模型",), ("Harness", "智能体"), ("手机端 App",), ("学生",)]
    W, top, step = 840, 76, 40
    xs = [70 + i * 140 for i in range(6)]
    msgs = [  # (从, 到, 文字, 返回虚线)
        (0, 1, "发现新邮件（含垃圾箱）", False),
        (1, 1, "规则判断，判断不了的交大模型", False),
        (1, 2, "按字段结构抽取", False),
        (2, 1, "字段 + 原文依据", True),
        (1, 1, "“72 小时内”换算为截止时刻，补全日期与时区；归并到岗位和事项", False),
        (1, 1, "冲突检测：与已有笔试时间重叠", False),
        (1, 3, "触发智能体（冲突）", False),
        (3, 3, "读取两边事项的改期规则、联系渠道", False),
        (3, 4, "推送方案卡，运行暂停", True),
        (4, 5, "带倒计时的卡片", False),
        (5, 4, "选“保留笔试，申请面试改期”", False),
        (4, 3, "回传选择，从检查点恢复", False),
        (3, 4, "改期申请草稿（确认卡片）", True),
        (5, 4, "检查后同意发送", False),
        (4, 1, "执行发信，开始跟进计时", False),
    ]
    phases = [(0, 6, "收信与抽取"), (6, 8, "智能体给出方案"), (8, 15, "学生确认并执行")]
    y0 = top + 26
    H = y0 + step * len(msgs) + 30
    f = Fig(W, H)
    for a, b, name in phases:  # 阶段底色
        ya, yb = y0 + step * a - 4, y0 + step * b - 4
        f.add(f'<rect x="6" y="{ya}" width="{W - 12}" height="{yb - ya - 2}" rx="6" fill="{"#EDF3F9" if a == 6 else "#F5F8FB"}"/>')
        f.text(W - 16, ya + 13, name, size=13, color=SUB, anchor="end", weight=600)
    for x in xs:
        f.add(f'<line x1="{x}" y1="{top - 12}" x2="{x}" y2="{H - 10}" stroke="#C3CDD8" stroke-width="1.2" stroke-dasharray="4 4"/>')
    for x, n in zip(xs, names):
        f.box(x - 64, 8, 128, 56, n[0], *n[1:], kind="core" if n[0] in ("云端工作流", "Harness") else "box")
    for i, (a, b, s, ret) in enumerate(msgs, 1):
        y = y0 + step * (i - 1) + 24
        if a == b:
            x = xs[a]
            f.add(f'<path d="M{x},{y - 8} H{x + 24} V{y + 7} H{x + 4}" fill="none" stroke="{LINE}" stroke-width="1.4" marker-end="url(#ah)"/>')
            f.text(x + 32, y, s, anchor="start", halo=True)
            cy = y - 8
        else:
            f.arrow([(xs[a], y), (xs[b], y)], s, ((xs[a] + xs[b]) / 2, y - 17), dashed=ret)
            cy = y
        f.add(f'<circle cx="{xs[a]}" cy="{cy}" r="9" fill="{INK}"/>')
        f.text(xs[a], cy, str(i), size=11, color="#fff", weight=600)
    return f


# ---------- 图 3-1 总体排期 ----------

D = dt.date
GANTT = [  # (阶段, [(名称, 开始, 结束 / None 为里程碑, 类型)])
    ("阶段 0　方案设计", [("选题、调研与方案设计", D(2026, 10, 30), D(2026, 11, 28), "done")]),
    ("阶段 1　主链路原型", [
        ("首周预研与工程骨架", D(2026, 11, 29), D(2026, 12, 5), ""),
        ("邮件同步与相关性判断", D(2026, 12, 6), D(2026, 12, 12), ""),
        ("抽取、程序校验与规则归并", D(2026, 12, 13), D(2026, 12, 19), ""),
        ("App 主界面、提醒与冲突检出", D(2026, 12, 20), D(2026, 12, 26), ""),
        ("联调、视频、统稿与匿名检查", D(2026, 12, 27), D(2026, 12, 30), ""),
        ("初赛提交（计划）", D(2026, 12, 30), None, "ms"),
        ("初赛官方截止", D(2027, 1, 15), None, "ms"),
    ]),
    ("阶段 2　智能体与增强能力", [
        ("补齐归并、简报与沉默提醒", D(2027, 1, 1), D(2027, 1, 7), ""),
        ("Harness 与共享工具层", D(2027, 1, 8), D(2027, 1, 21), ""),
        ("三类智能体任务与跟进机制", D(2027, 1, 22), D(2027, 2, 5), ""),
        ("春节缓冲", D(2027, 2, 6), D(2027, 2, 12), "buffer"),
        ("分享导入与页面读取", D(2027, 2, 13), D(2027, 2, 26), ""),
        ("降级运行、接入状态与模式切换", D(2027, 2, 27), D(2027, 3, 7), ""),
    ]),
    ("阶段 3　评测与真实试用", [
        ("内测修复与上架申请", D(2027, 3, 8), D(2027, 3, 14), ""),
        ("真实试用（两至三周）", D(2027, 3, 15), D(2027, 4, 4), ""),
        ("对照评测与性能流量测试", D(2027, 3, 15), D(2027, 4, 4), ""),
        ("复赛材料与视频", D(2027, 3, 22), D(2027, 4, 14), ""),
        ("区域赛评审截止", D(2027, 4, 15), None, "ms"),
    ]),
    ("阶段 4　全国赛", [
        ("全国复赛提交", D(2027, 4, 19), None, "ms"),
        ("按反馈迭代", D(2027, 4, 20), D(2027, 4, 30), ""),
        ("决赛材料与答辩准备", D(2027, 5, 1), D(2027, 5, 18), ""),
        ("全国决赛答辩", D(2027, 5, 22), None, "ms"),
    ]),
]


def gantt() -> Fig:
    W, NAME, RH, HEAD = 800, 240, 23, 52
    start, end = D(2026, 10, 25), D(2027, 6, 8)
    x0, x1 = NAME + 12, W - 16
    k = (x1 - x0) / (end - start).days

    def X(d):
        return x0 + (d - start).days * k

    rows = sum(1 + len(t) for _, t in GANTT)
    H = HEAD + rows * RH + 12
    f = Fig(W, H)
    # 月份网格与表头
    months = [D(2026, 11, 1), D(2026, 12, 1), D(2027, 1, 1), D(2027, 2, 1), D(2027, 3, 1), D(2027, 4, 1), D(2027, 5, 1), D(2027, 6, 1), end]
    f.text(X(D(2026, 12, 1)), 12, "2026 年", size=13, color=SUB, weight=600)
    f.text((X(D(2027, 1, 1)) + x1) / 2, 12, "2027 年", size=13, color=SUB, weight=600)
    f.add(f'<line x1="{X(D(2027, 1, 1))}" y1="2" x2="{X(D(2027, 1, 1))}" y2="22" stroke="#B9C5D3"/>')
    prev = start
    for m in months:
        mid = (X(prev) + X(m)) / 2
        if (m - prev).days >= 20:
            f.text(mid, 36, f"{prev.month} 月", size=13, color=SUB)
        if m != end:
            f.add(f'<line x1="{X(m)}" y1="26" x2="{X(m)}" y2="{H - 8}" stroke="#DCE3EA" stroke-width="1"/>')
        prev = m
    f.add(f'<line x1="8" y1="{HEAD - 2}" x2="{W - 8}" y2="{HEAD - 2}" stroke="#9DADC0" stroke-width="1.2"/>')
    colors = {"": ("#4A78A8", "#2F5D8C"), "done": ("#AEBBC9", "#8C9CB0"), "buffer": ("#F1C38E", "#D9822B")}
    y = HEAD
    for gi, (phase, tasks) in enumerate(GANTT):
        gh = (1 + len(tasks)) * RH
        if gi % 2 == 0:
            f.add(f'<rect x="8" y="{y}" width="{W - 16}" height="{gh}" fill="#F5F8FB"/>')
        f.text(14, y + RH / 2, phase, size=15, color=INK, anchor="start", weight=600)
        y += RH
        for name, a, b, kind in tasks:
            cy = y + RH / 2
            f.text(30, cy, name, size=14, color=INK if kind != "ms" else SUB, anchor="start")
            if kind == "ms":
                xm = X(a)
                f.add(f'<path d="M{xm},{cy - 7} L{xm + 7},{cy} L{xm},{cy + 7} L{xm - 7},{cy} Z" fill="{INK}"/>')
                right = xm + 60 < W
                f.text(xm + 12 if right else xm - 12, cy, f"{a.month:02d}-{a.day:02d}", size=13, color=SUB,
                       anchor="start" if right else "end")
            else:
                fill, stroke = colors[kind]
                xa, xb = X(a), X(b + dt.timedelta(days=1))
                f.add(f'<rect x="{xa:.1f}" y="{cy - 6}" width="{xb - xa:.1f}" height="12" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1"/>')
            y += RH
    return f


def main() -> None:
    for name, fn in [("1-1-系统工作流程概览", overview), ("2-1-系统架构", architecture),
                     ("2-2-面试邀请的处理时序", sequence), ("3-1-总体排期", gantt)]:
        print(fn().save(name))


if __name__ == "__main__":
    main()
