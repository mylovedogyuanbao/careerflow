"""公司剧本：30 家虚构公司各自的招聘来信流程（管理端"测试管理"页用）。

- 每家公司的流程长度不同：有的刚网申，有的已经发 Offer，多数停在测评、笔试、面试之间；中间夹着改期、取消、未通过。
- 岗位类型：16 家校招、10 家实习（其中 3 家前几封没写明），4 家通篇写得模糊（应保持未分类）；另有 2 家校招前几封没写明。
- 公司、域名、链接、地址全部虚构（域名带 -sim）；正文日期按投放当天推算，所以任何一天投放都是"将来的安排"。
- 改期、取消类来信不写原定日期（原来那封可能是几天前投放的），只说"原定的××"，由系统自己挂回原事项。
"""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass

from .testkit import Step, at, dtext, expect_field, expect_job_type, expect_time

@dataclass
class Company:
    key: str
    name: str
    domain: str
    position: str
    job_type: str  # 真实类型：校招 / 实习 / 未分类（通篇没写明）
    steps: list[Step]
    reveal: int = 1  # 从第几封起写明类型；0 = 通篇写得模糊

    @property
    def progress(self) -> str:
        """剧本最后一封所处的阶段，列表里显示"流程停在哪一步"。"""
        return self.steps[-1].label if self.steps else "-"

    @property
    def type_note(self) -> str:
        if self.reveal == 0:
            return "类型写得模糊"
        if self.reveal > 1:
            return f"{self.job_type}（第 {self.reveal} 封起才写明）"
        return self.job_type


def _code(*parts: str) -> str:
    return hashlib.sha1("/".join(parts).encode()).hexdigest()[:6]


def _hm(h: int, m: int) -> str:
    return f"{h}:{m:02d}"


BATCH = {"校招": "2027届校园招聘", "实习": "2027暑期实习"}
TEAM = {"校招": "校园招聘组", "实习": "实习生招聘组"}


class _B:
    """按公司生成各类来信。每个方法返回一封 Step；时间参数 d 为"投放当天之后第几天"。

    岗位类型的写法分三种：一开始就写明（"2027届校园招聘""2027暑期实习"）；通篇不写（只说"岗位""人力资源部"）；
    前几封不写、从第 reveal 封起写明。每封都核对"投放到这一封时岗位类型应是什么"。
    """

    def __init__(self, key: str, name: str, domain: str, position: str, job_type: str, reveal: int, hr: str = "hr"):
        self.key, self.name, self.domain, self.position, self.job_type = key, name, domain, position, job_type
        self.reveal = reveal
        self.sender = f"{hr}@{domain}"
        self.last = 0  # 上一封来信安排到第几天：同一家公司后面的步骤一定比前面晚
        self.n = 0  # 正在生成第几封

    def _day(self, d: int) -> int:
        """按步骤递增：比上一步早或同一天的，顺延到上一步的次日。这样整家剧本同一天投放，日期也前后有序。"""
        d = max(d, self.last + 1)
        self.last = d
        return d

    def _next(self) -> tuple[str, str]:
        """开始生成下一封，返回这封里的批次说法与落款：没到写明的那封时都写得模糊。"""
        self.n += 1
        if self.reveal and self.n >= self.reveal:
            return BATCH[self.job_type], self.name + TEAM[self.job_type]
        return "", self.name + "人力资源部"

    def _step(self, label: str, subject: str, body, note: str, checks=None) -> Step:
        want = self.job_type if self.reveal and self.n >= self.reveal else "未分类"
        name, base = self.name, checks or (lambda db, u, b: [])
        return Step(subject, body, note, lambda db, u, b: base(db, u, b) + [expect_job_type(db, u, name, want)],
                    self.sender, label=label, from_name=f"{self.name}招聘", day=self.last)

    # ---- 网申 ----
    def apply(self, d: int = 3) -> Step:
        d = self._day(d)
        batch, team = self._next()
        n, p = self.name, self.position
        return self._step(
            "网申确认", f"{n}｜已收到你的「{p}」岗位申请",
            lambda b: (f"同学你好：\n\n感谢你投递{n}{batch}「{p}」岗位，你的简历已进入筛选环节。"
                       f"筛选结果将在{dtext(d, b)}前通过邮件通知，请留意邮箱（包括垃圾邮件箱）。\n\n"
                       f"如需修改简历，可在{dtext(d - 2, b)} 23:59前登录 https://{self.domain}/apply 更新。\n\n{team}"),
            "网申确认：只有简历修改截止，无需确认")

    # ---- 测评 ----
    def assess(self, d: int = 2, minutes: int = 45) -> Step:
        d = self._day(d)
        batch, team = self._next()
        n, p = self.name, self.position
        link = f"https://assess.{self.domain}/t/{_code(self.key, 'assess')}"
        return self._step(
            "在线测评", f"{n}｜{p} 在线测评邀请",
            lambda b: (f"你好：\n\n你申请的{n}{batch}「{p}」岗位已进入测评环节。请在{dtext(d, b)} 23:59前完成在线测评，"
                       f"测评约需{minutes}分钟，开始后不可暂停，请在网络稳定的环境下作答。\n\n测评入口：{link}\n\n无需回复本邮件。\n{team}"),
            "测评：只有完成截止，没有开始时间",
            lambda db, u, b: [expect_time(db, u, n, "测评", "end_at", at(d, 23, 59, b))])

    # ---- 笔试 ----
    def written(self, d: int = 4, h: int = 19, m: int = 0, mins: int = 90, confirm: int = 1) -> Step:
        prev = self.last
        d = self._day(d)
        batch, team = self._next()
        confirm = min(max(confirm, prev), d - 1) if d > 1 else 0  # 确认截止在上一步之后、笔试之前
        n, p = self.name, self.position
        link = f"https://campus.{self.domain}/exam/{_code(self.key, 'exam')}"
        end = dt.datetime(2000, 1, 1, h, m) + dt.timedelta(minutes=mins)
        return self._step(
            "笔试邀请", f"【{n}】{p} 笔试邀请",
            lambda b: (f"同学你好：\n\n恭喜你通过{n}{batch}「{p}」岗位简历筛选，现邀请你参加线上笔试：\n\n"
                       f"笔试时间：{dtext(d, b)} {_hm(h, m)}-{_hm(end.hour, end.minute)}\n"
                       f"笔试形式：线上，需开启摄像头，开考15分钟后不得进入\n\n"
                       f"请于{dtext(confirm, b)} 18:00前点击以下链接确认参加，逾期未确认视为放弃：\n{link}\n\n{team}"),
            "笔试邀请：点链接确认、有确认截止",
            lambda db, u, b: [expect_time(db, u, n, "笔试", "start_at", at(d, h, m, b)),
                              expect_time(db, u, n, "笔试", "confirm_deadline", at(confirm, 18, 0, b))])

    def written_move(self, d: int = 5, h: int = 14, m: int = 0) -> Step:
        d = self._day(d)
        batch, team = self._next()
        n, p = self.name, self.position
        return self._step(
            "笔试改期", f"{n}｜笔试时间调整通知",
            lambda b: (f"同学你好：\n\n因考试系统维护，原定的{n}{batch}「{p}」岗位线上笔试调整为{dtext(d, b)} {_hm(h, m)}开始，"
                       f"考试时长、形式和登录链接均不变，已确认的同学无需重新确认。\n\n给你带来不便，敬请谅解。\n{team}"),
            "笔试改期：只写新时间，挂回原笔试",
            lambda db, u, b: [expect_time(db, u, n, "笔试", "start_at", at(d, h, m, b))])

    # ---- 面试 ----
    def interview(self, rnd: str = "一面", d: int = 3, h: int = 10, m: int = 0, onsite: str = "", confirm: str = "reply",
                  again: bool = False) -> Step:
        d = self._day(d)
        batch, team = self._next()
        n, p = self.name, self.position
        where = (f"面试形式：线下，地点：{onsite}（请携带纸质简历一份、学生证）" if onsite
                 else f"面试形式：视频面试，会议链接：https://meet.{self.domain}/r/{_code(self.key, rnd)}")
        how = {"reply": "请在收到邮件后24小时内回复本邮件确认是否参加；如时间冲突，可回复说明，我们尽量协调。",
               "link": f"请于{{c}} 12:00前点击链接确认：https://campus.{self.domain}/confirm/{_code(self.key, rnd, 'c')}",
               "none": "无需回复，到时准时参加即可。"}[confirm]
        return self._step(
            rnd + ("（重排）" if again else ""), f"{n}｜{p} {rnd}邀请" + ("（重新安排）" if again else ""),
            lambda b: (f"你好：\n\n你投递的{n}{batch}「{p}」岗位已进入{rnd}环节，安排如下：\n\n面试时间：{dtext(d, b)} {_hm(h, m)}\n{where}\n\n"
                       + how.replace("{c}", dtext(max(d - 1, 1), b)) + f"\n\n{team}"),
            f"{rnd}邀请" + ("（线下）" if onsite else "（视频）"),
            lambda db, u, b: [expect_time(db, u, n, "面试", "start_at", at(d, h, m, b))])

    def interview_move(self, rnd: str = "一面", d: int = 4, h: int = 15, m: int = 0) -> Step:
        d = self._day(d)
        _, team = self._next()
        n = self.name
        return self._step(
            f"{rnd}改期", f"Re: {n}｜{rnd}时间调整",
            lambda b: (f"同学你好：\n\n由于面试官行程变动，你原定的{rnd}调整为{dtext(d, b)} {_hm(h, m)}，形式不变。"
                       f"\n\n如新时间不方便，请直接回复本邮件说明。\n{team}"),
            f"{rnd}改期：只写新时间，挂回原面试",
            lambda db, u, b: [expect_time(db, u, n, "面试", "start_at", at(d, h, m, b))])

    def interview_cancel(self, rnd: str = "一面") -> Step:
        _, team = self._next()
        n = self.name
        return self._step(
            f"{rnd}取消", f"{n}｜{rnd}取消通知",
            lambda b: (f"同学你好：\n\n很抱歉，因岗位安排调整，你原定的{rnd}取消，后续安排将另行邮件通知。\n\n{team}"),
            f"{rnd}取消：挂回原面试并标为已取消",
            lambda db, u, b: [expect_field(db, u, n, "面试", "cancelled", True)])

    # ---- 结果 ----
    def reject(self, after: str = "面试") -> Step:
        batch, team = self._next()
        n, p = self.name, self.position
        return self._step(
            "未通过", f"{n}｜感谢你参加「{p}」岗位{after}",
            lambda b: (f"同学你好：\n\n感谢你对{n}的关注和投入。经过综合评估，很遗憾你暂未通过本次{batch}「{p}」岗位的{after}环节。"
                       f"你的简历将进入我们的人才库，后续有合适机会会再联系你。\n\n祝求职顺利！\n{team}"),
            "未通过：岗位结果应记为未通过，无新事项")

    def offer(self, d: int = 5) -> Step:
        d = self._day(d)
        batch, team = self._next()
        n, p = self.name, self.position
        link = f"https://offer.{self.domain}/{_code(self.key, 'offer')}"
        what = "实习录用通知" if batch == BATCH["实习"] else "录用意向"
        return self._step(
            "Offer", f"{n}｜{p} 录用意向通知",
            lambda b: (f"同学你好：\n\n恭喜！你已通过{n}{batch}「{p}」岗位全部面试，我们很高兴向你发出{what}。"
                       f"薪资福利、报到时间等详见附件及以下链接。\n\n请于{dtext(d, b)} 18:00前登录以下链接确认是否接受，逾期视为放弃：\n{link}\n\n"
                       f"如有疑问可回复本邮件。\n{team}"),
            "Offer：有接受截止，点链接确认",
            lambda db, u, b: [expect_time(db, u, n, "Offer", "confirm_deadline", at(d, 18, 0, b))])

    def checkup(self, d: int = 7, h: int = 8, m: int = 30) -> Step:
        d = self._day(d)
        _, team = self._next()
        n = self.name
        return self._step(
            "入职体检", f"{n}｜入职体检安排",
            lambda b: (f"同学你好：\n\n请于{dtext(d, b)} {_hm(h, m)}到{n}指定体检中心（虚构地址：滨江路88号康宁体检中心3楼）参加入职体检，"
                       "体检前一晚10点后请禁食禁水，携带身份证原件。体检费用由公司承担。\n\n无需回复。\n" + team),
            "体检：线下、有准备事项",
            lambda db, u, b: [expect_time(db, u, n, "体检", "start_at", at(d, h, m, b))])


def _co(key: str, name: str, domain: str, position: str, job_type: str, build, reveal: int = 1) -> Company:
    """job_type 为真实类型；reveal：从第几封起写明类型（1 = 一开始就写明，0 = 通篇模糊，此时 job_type 应为 未分类）。"""
    b = _B(key, name, domain, position, job_type, reveal)
    return Company(key, name, domain, position, job_type, build(b), reveal)


COMPANIES: list[Company] = [
    # —— 才开始第一步 ——
    _co("qiwu", "栖梧科技", "qiwu-sim.cn", "后端开发工程师", "校招", lambda b: [b.apply()]),
    _co("beichen", "北辰半导体", "beichen-sim.com", "芯片验证工程师", "校招", lambda b: [b.assess(d=3)]),
    _co("diecui", "叠翠互娱", "diecui-sim.com", "游戏策划", "未分类", lambda b: [b.written(d=5, h=14, mins=120)], reveal=0),
    _co("tinglan", "听澜传媒", "tinglan-sim.cn", "视频剪辑实习生", "实习", lambda b: [b.interview("一面", d=2, h=16, confirm="none")]),
    # —— 两三步 ——
    _co("yunshan", "云杉数据", "yunshan-sim.com", "数据分析师", "校招", lambda b: [b.apply(), b.assess(d=2, minutes=60)], reveal=2),
    _co("qingxiu", "青岫软件", "qingxiu-sim.cn", "前端开发实习生", "实习", lambda b: [b.written(d=3, h=20), b.interview("一面", d=4, h=11)]),
    _co("shanhe", "杉禾农业", "shanhe-sim.com", "数据工程师", "未分类", lambda b: [b.assess(d=2), b.interview("一面", d=5, h=9, m=30)], reveal=0),
    _co("yanhui", "雁回通信", "yanhui-sim.com", "通信算法工程师", "校招", lambda b: [b.apply(), b.written(d=6, h=19, m=30)]),
    _co("guanfu", "观复建筑", "guanfu-sim.cn", "BIM工程师", "未分类",
        lambda b: [b.written(d=4, h=10), b.interview("一面", d=6, h=14, onsite="杭州市西湖区观复设计院2号楼5层")], reveal=0),
    _co("fuxiao", "拂晓机器人", "fuxiao-sim.com", "机器人算法实习生", "实习",
        lambda b: [b.assess(d=2), b.written(d=4, h=15), b.written_move(d=5, h=19)]),
    _co("lanzhou", "澜舟物流", "lanzhou-sim.cn", "管理培训生", "校招",
        lambda b: [b.apply(), b.assess(d=3, minutes=30), b.interview("群面", d=5, h=13, m=30, onsite="上海市闵行区澜舟物流园区A座会议中心", confirm="link")]),
    _co("yuanfan", "远帆航天", "yuanfan-sim.com", "软件测试工程师", "校招", lambda b: [b.apply(), b.written(d=3, h=19), b.reject("笔试")]),
    _co("bailu", "白鹭文旅", "bailu-sim.cn", "新媒体运营实习生", "实习", lambda b: [b.apply(), b.interview("一面", d=3, h=15), b.reject("一面")]),
    _co("fulan", "浮岚云", "fulan-sim.com", "云原生开发工程师", "校招",
        lambda b: [b.written(d=3, h=19), b.interview("一面", d=4, h=10, m=30), b.interview("二面", d=6, h=16)]),
    _co("langyue", "朗月咨询", "langyue-sim.com", "咨询分析师", "实习",
        lambda b: [b.apply(), b.assess(d=2, minutes=70), b.interview("案例面试", d=5, h=9, onsite="北京市朝阳区朗月大厦18层", confirm="link")], reveal=3),
    _co("lanshan", "岚山制药", "lanshan-sim.cn", "医药数据分析师", "校招", lambda b: [b.apply(), b.assess(d=2), b.reject("测评")]),
    _co("hanting", "寒汀游戏", "hanting-sim.com", "客户端开发工程师", "未分类",
        lambda b: [b.written(d=3, h=14), b.interview("一面", d=5, h=19), b.interview_cancel("一面")], reveal=0),
    _co("qingchuan", "晴川地图", "qingchuan-sim.cn", "GIS开发实习生", "实习",
        lambda b: [b.apply(), b.written(d=3, h=16), b.interview("一面", d=5, h=10)]),
    # —— 四五步 ——
    _co("jiyue", "霁月医疗", "jiyue-sim.com", "医学影像算法工程师", "实习",
        lambda b: [b.apply(), b.assess(d=2), b.written(d=4, h=19), b.interview("一面", d=6, h=14, m=30)], reveal=4),
    _co("yanchi", "砚池教育", "yanchi-sim.cn", "产品经理", "校招",
        lambda b: [b.assess(d=2), b.interview("一面", d=3, h=11), b.interview("二面", d=5, h=15), b.reject("二面")]),
    _co("zhuxi", "竹溪证券", "zhuxi-sim.com", "量化研究实习生", "实习",
        lambda b: [b.written(d=3, h=19), b.interview("一面", d=4, h=16), b.interview_move("一面", d=5, h=10), b.interview("二面", d=7, h=14)]),
    _co("xiguang", "曦光新能源", "xiguang-sim.com", "电池算法工程师", "实习",
        lambda b: [b.written(d=3, h=10), b.interview("一面", d=4, h=15), b.interview("二面", d=6, h=10), b.offer(d=6)], reveal=4),
    _co("nanzhi", "南枝电商", "nanzhi-sim.cn", "Java开发工程师", "校招",
        lambda b: [b.written(d=3, h=19), b.written_move(d=4, h=19, m=30), b.interview("一面", d=5, h=14), b.interview_move("一面", d=6, h=16)]),
    _co("zhiyao", "知遥智能", "zhiyao-sim.com", "大模型应用实习生", "实习",
        lambda b: [b.assess(d=2), b.interview("一面", d=3, h=20), b.interview("二面", d=5, h=11), b.offer(d=4)]),
    _co("moyuan", "墨渊安全", "moyuan-sim.com", "安全研究员", "校招",
        lambda b: [b.written(d=3, h=14), b.interview("一面", d=4, h=19, m=30), b.interview("二面", d=6, h=15),
                   b.interview_cancel("二面"), b.interview("二面", d=8, h=10, again=True)]),
    _co("linquan", "林泉保险", "linquan-sim.cn", "精算管理培训生", "校招",
        lambda b: [b.assess(d=2), b.written(d=4, h=9), b.interview("一面", d=5, h=14),
                   b.interview("二面", d=7, h=10, onsite="深圳市福田区林泉保险大厦26层"), b.interview("HR面", d=9, h=16, confirm="none")]),
    _co("guihang", "归航航空", "guihang-sim.com", "IT运维工程师", "校招",
        lambda b: [b.written(d=3, h=19), b.interview("一面", d=4, h=9), b.interview("二面", d=6, h=14, onsite="成都市双流区归航航空运行中心"),
                   b.interview("HR面", d=7, h=11, confirm="none"), b.offer(d=7)], reveal=5),
    # —— 一路到 Offer ——
    _co("luming", "鹿鸣汽车", "luming-sim.com", "嵌入式软件工程师", "校招",
        lambda b: [b.written(d=3, h=19), b.interview("一面", d=4, h=10), b.interview("二面", d=6, h=14, onsite="武汉市经开区鹿鸣汽车研发中心"),
                   b.interview("HR面", d=7, h=16, confirm="none"), b.offer(d=5), b.checkup(d=8)]),
    _co("songjian", "松间银行", "songjian-sim.cn", "信息科技岗", "校招",
        lambda b: [b.apply(), b.written(d=4, h=9, mins=150), b.interview("一面", d=5, h=9, onsite="南京市建邺区松间银行总行大楼", confirm="link"),
                   b.interview("二面", d=7, h=14, onsite="南京市建邺区松间银行总行大楼"), b.interview("HR面", d=8, h=10, confirm="none"), b.offer(d=7)]),
    _co("xingcha", "星槎芯片", "xingcha-sim.com", "数字IC设计工程师", "校招",
        lambda b: [b.assess(d=2), b.written(d=3, h=19), b.interview("一面", d=4, h=14), b.interview("二面", d=5, h=10),
                   b.interview("总监面", d=7, h=15), b.interview("HR面", d=8, h=11, confirm="none"), b.offer(d=6), b.checkup(d=10, h=9)]),
]


def company(key: str) -> Company:
    for c in COMPANIES:
        if c.key == key:
            return c
    raise KeyError(key)
