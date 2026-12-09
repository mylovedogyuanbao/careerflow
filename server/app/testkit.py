"""测试管理：模拟招聘方来信的剧本、投放方式与结果核对（管理端"测试管理"页、scripts/demo_mail.py 共用）。

约束：
- 只模拟虚构公司（域名带 -sim），每封信带 X-Yingyue-Demo 信头，正文注明为演示数据；
- 只投放给标为"测试账号"的用户：直接注入其通知，或经 SMTP 寄到该账号已绑定的邮箱，不能填任意收件人。
"""

from __future__ import annotations

import datetime as dt
import secrets
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Callable
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, logutil, pipeline
from .models import Event, Job, Mailbox, Notice, Reminder, User, now

TZ = ZoneInfo("Asia/Shanghai")
WD = "一二三四五六日"
DEMO_FOOTER = "\n\n——\n（应约演示数据：公司、链接、电话均为虚构）"
log = logutil.get("testkit")


def day(n: int, base: dt.date | None = None) -> dt.date:
    return (base or dt.datetime.now(TZ).date()) + dt.timedelta(days=n)


def dtext(n: int, base: dt.date | None = None) -> str:
    d = day(n, base)
    return f"{d.month}月{d.day}日（周{WD[d.weekday()]}）"


def at(n: int, hour: int, minute: int = 0, base: dt.date | None = None) -> dt.datetime:
    d = day(n, base)
    return dt.datetime(d.year, d.month, d.day, hour, minute, tzinfo=TZ)


# ---------- 核对 ----------

@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


def _job(db: Session, uid: int, company: str) -> Job | None:
    return db.scalars(select(Job).where(Job.user_id == uid, Job.company.contains(company))).first()


def _event(db: Session, uid: int, company: str, stage: str) -> Event | None:
    j = _job(db, uid, company)
    if j is None:
        return None
    evs = [e for e in j.events if e.stage == stage]
    return evs[-1] if evs else None


def _fmt(t: dt.datetime | None) -> str:
    return t.astimezone(TZ).strftime("%m-%d %H:%M") if t else "空"


def expect_time(db, uid, company, stage, field_name, want: dt.datetime | None) -> Check:
    e = _event(db, uid, company, stage)
    got = getattr(e, field_name) if e else None
    return Check(f"{company}{stage}·{field_name}", e is not None and got == want, f"期望 {_fmt(want)}，实际 {_fmt(got)}")


def expect_conflicts(db, uid, n: int) -> Check:
    c = pipeline.find_conflicts(db, uid)
    clash = [x for x in c if x["kind"] == "clash"]
    return Check("时间冲突数", len(clash) == n, f"期望 {n}，实际 {len(clash)}")


def expect_notice_state(db, uid, subject_part: str, state: str) -> Check:
    n = db.scalars(select(Notice).where(Notice.user_id == uid, Notice.subject.contains(subject_part))
                   .order_by(Notice.id.desc())).first()
    got = n.state if n else "未找到"
    extra = "，正文已丢弃" if n is not None and state == "irrelevant" and n.body is None else ""
    return Check(f"「{subject_part}」处理结果", got == state, f"期望 {state}，实际 {got}{extra}")


def expect_field(db, uid, company, stage, field_name, want) -> Check:
    e = _event(db, uid, company, stage)
    got = getattr(e, field_name) if e else None
    return Check(f"{company}{stage}·{field_name}", got == want, f"期望 {want}，实际 {got}")


def expect_job_type(db, uid, company, want) -> Check:
    j = _job(db, uid, company)
    return Check(f"{company}·岗位类型", j is not None and j.job_type == want, f"期望 {want}，实际 {j.job_type if j else '无岗位'}")


# ---------- 剧本 ----------

@dataclass
class Step:
    subject: str
    body: Callable[[dt.date], str]
    note: str
    checks: Callable[[Session, int, dt.date], list[Check]] = field(default=lambda db, uid, b: [])
    sender: str = "campus@demo-sim.cn"
    label: str = ""  # 列表里显示的短名，如"笔试邀请"
    from_name: str = ""  # 邮件投递时的发件人显示名
    day: int | None = None  # 公司剧本：这封安排到投放后第几天（同一家按步骤递增）


@dataclass
class Scenario:
    key: str
    title: str
    desc: str
    steps: list[Step]


SCENARIOS: list[Scenario] = [
    Scenario("main", "主线：邀请 → 冲突 → 改期 → 无关邮件", "演示视频用的完整故事，6 封", [
        Step("【澄岚科技】2027届校园招聘笔试邀请",
             lambda b: (f"同学你好：\n\n感谢你投递澄岚科技2027届校园招聘「后端开发工程师」岗位。你已通过简历筛选，现邀请你参加线上笔试：\n\n"
                        f"笔试时间：{dtext(3, b)} 19:00-21:00\n笔试形式：线上，需开启摄像头，开考15分钟后不得进入\n\n"
                        f"请于{dtext(1, b)} 18:00前点击以下链接确认参加，逾期未确认视为放弃：\nhttps://campus.chenglan-sim.cn/confirm/a1b2c3\n\n"
                        "本场笔试仅此一场，不安排补考。\n\n澄岚科技校园招聘组"),
             "笔试邀请：点链接确认、有截止、只有一场",
             lambda db, u, b: [expect_time(db, u, "澄岚", "笔试", "start_at", at(3, 19, 0, b)),
                               expect_time(db, u, "澄岚", "笔试", "confirm_deadline", at(1, 18, 0, b)),
                               expect_time(db, u, "澄岚", "笔试", "latest_entry_at", at(3, 19, 15, b)),
                               expect_field(db, u, "澄岚", "笔试", "confirm_method", "点链接")],
             "campus@chenglan-sim.cn"),
        Step("青禾智能｜算法工程师 一面邀请",
             lambda b: (f"你好，\n\n你投递的青禾智能2027届「算法工程师」岗位已通过初筛，邀请你参加一面：\n\n"
                        f"时间：{dtext(3, b)} 19:30\n形式：飞书视频面试，会议链接将在面试前一天发送\n\n"
                        "请在收到本邮件后48小时内回复本邮件确认是否参加。如时间冲突，可回复说明，我们可以调整到次日上午。\n\n"
                        "青禾智能 招聘团队\n联系人：王老师 recruit@qinghe-sim.com"),
             "面试邀请：与上一封的笔试时间冲突",
             lambda db, u, b: [expect_time(db, u, "青禾", "面试", "start_at", at(3, 19, 30, b)),
                               expect_field(db, u, "青禾", "面试", "confirm_method", "回复邮件"),
                               expect_conflicts(db, u, 1)],
             "recruit@qinghe-sim.com"),
        Step("远岫网络 产品经理岗位在线测评",
             lambda b: (f"你好，\n\n你申请的远岫网络2027届校招「产品经理」岗位已进入测评环节。请在{dtext(2, b)} 23:59前完成在线职业性格测评，"
                        "测评约需40分钟，开始后不可暂停。\n\n测评入口：https://assess.yuanxiu-sim.com/t/88213\n\n无需回复本邮件。\n远岫网络招聘团队"),
             "测评：只有完成截止",
             lambda db, u, b: [expect_time(db, u, "远岫", "测评", "end_at", at(2, 23, 59, b)),
                               expect_time(db, u, "远岫", "测评", "start_at", None)],
             "hr@yuanxiu-sim.com"),
        Step("Re: 青禾智能｜算法工程师 一面邀请",
             lambda b: (f"同学你好，\n\n收到你的说明。你的一面已调整为：{dtext(4, b)} 10:00，形式不变（飞书视频面试）。\n\n"
                        "如无问题无需再回复，祝顺利！\n\n青禾智能 招聘团队"),
             "改期：挂回原面试，冲突解除",
             lambda db, u, b: [expect_time(db, u, "青禾", "面试", "start_at", at(4, 10, 0, b)),
                               expect_time(db, u, "青禾", "面试", "previous_start", at(3, 19, 30, b)),
                               expect_conflicts(db, u, 0)],
             "recruit@qinghe-sim.com"),
        Step("星垣金融 2027暑期实习生面试安排",
             lambda b: (f"同学你好：\n\n欢迎参加星垣金融2027暑期实习生（风险管理方向）面试。\n面试时间：{dtext(5, b)} 14:00\n"
                        "面试地点：线下，上海市浦东新区星垣大厦12楼（请携带简历纸质版两份、学生证）\n\n"
                        "请于面试前一天中午12点前点击链接确认：https://hr.xingyuan-sim.com/c/77\n\n星垣金融人力资源部"),
             "实习类：用于演示求职模式切换",
             lambda db, u, b: [expect_job_type(db, u, "星垣", "实习"),
                               expect_time(db, u, "星垣", "面试", "start_at", at(5, 14, 0, b))],
             "hr@xingyuan-sim.com"),
        Step("为你推荐：12个高薪后端岗位正在招聘",
             lambda b: ("根据你的求职意向，为你推荐以下热门职位：\n1. 某互联网公司 后端开发 30-50K\n2. 某金融科技公司 Java 工程师\n"
                        "……\n点击查看更多职位推荐。\n\n如不想再收到此类邮件，请点击退订。"),
             "无关：职位推荐，应被过滤、不保存正文",
             lambda db, u, b: [expect_notice_state(db, u, "为你推荐", "irrelevant")],
             "newsletter@jobs-sim.com"),
    ]),
    Scenario("edge", "边界：取消、只写钟点、星期不符", "检验取消归并与待核实，3 封", [
        Step("拾光游戏 客户端开发 笔试通知",
             lambda b: (f"同学你好，你投递的拾光游戏「客户端开发工程师」岗位笔试安排在{dtext(6, b)} 15:00，线上进行，"
                        "请提前10分钟登录。\n\n拾光游戏招聘组"),
             "笔试邀请",
             lambda db, u, b: [expect_time(db, u, "拾光", "笔试", "start_at", at(6, 15, 0, b))],
             "hr@shiguang-sim.com"),
        Step("拾光游戏 笔试取消通知",
             lambda b: "同学你好，因系统升级，原定的客户端开发工程师笔试取消，后续安排另行通知，抱歉。\n\n拾光游戏招聘组",
             "取消：挂回原笔试并标为已取消",
             lambda db, u, b: [expect_field(db, u, "拾光", "笔试", "cancelled", True)],
             "hr@shiguang-sim.com"),
        Step("二面安排",
             lambda b: "同学你好，你的二面安排在上午10点，请准时参加。",
             "只写钟点、没写公司和日期：应进入待核实",
             lambda db, u, b: [expect_notice_state(db, u, "二面安排", "review")],
             "noreply@hr-sim.com"),
    ]),
]


def scenario(key: str) -> Scenario:
    for s in SCENARIOS:
        if s.key == key:
            return s
    raise KeyError(key)


# ---------- 投放 ----------

def inject(db: Session, user: User, step: Step, base: dt.date) -> Notice:
    """直接注入：不经过邮件服务器，当作收件箱里刚到的一封邮件处理（同步执行）。"""
    n = Notice(user_id=user.id, source="email", folder="inbox", demo=True,
               message_id=f"<sim-{secrets.token_hex(6)}@demo-sim>", sender=step.sender, subject=step.subject,
               body=step.body(base) + DEMO_FOOTER, received_at=now(), trace_id=logutil.new_trace())
    db.add(n)
    db.commit()
    pipeline.process(db, n)
    db.refresh(n)
    log.info("injected", notice=n.id, user=user.id)
    return n


def sender_configured() -> bool:
    return bool(config.get("TEST_SENDER_ADDRESS") and config.get("TEST_SENDER_AUTH_CODE") and config.get("TEST_SENDER_SMTP_HOST"))


def mail(db: Session, user: User, step: Step, base: dt.date) -> str:
    """邮件投递：用测试发件箱寄到该测试账号已绑定的邮箱（收件人只能是它）。返回收件地址。"""
    mb = db.scalars(select(Mailbox).where(Mailbox.user_id == user.id)).first()
    if mb is None:
        raise ValueError("该测试账号还没有绑定邮箱")
    addr = config.get("TEST_SENDER_ADDRESS")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = formataddr((step.from_name, addr)) if step.from_name else addr, mb.address, step.subject
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=addr.split("@")[1])
    m["X-Yingyue-Demo"] = "1"
    m.set_content(step.body(base) + DEMO_FOOTER)
    with smtplib.SMTP_SSL(config.get("TEST_SENDER_SMTP_HOST"), int(config.get("TEST_SENDER_SMTP_PORT", "465")), timeout=30) as s:
        s.login(addr, config.get("TEST_SENDER_AUTH_CODE"))
        s.send_message(m)
    log.info("mailed", user=user.id, to=mb.address)
    return mb.address


def reset_user(db: Session, user: User) -> None:
    """清空测试账号的业务数据（保留账号和绑定的邮箱）。"""
    from .models import AgentRun, SentMail
    for model in (Reminder, Notice, Job, AgentRun, SentMail):  # 卡片、别名、轨迹随岗位 / 运行级联删除
        db.query(model).filter(model.user_id == user.id).delete()
    db.commit()
