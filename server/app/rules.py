"""规则先行的相关性判断（02 §2.3.1）。规则判不了的交大模型。"""

from __future__ import annotations

import re

# 常见招聘系统与测评平台的发件域名（初始名单人工整理，后续由"大模型多次判为相关 + 人工确认"补充）
RECRUIT_DOMAINS = {
    "mokahr.com", "hotjob.cn", "zhiye.com", "beisen.com", "italent.cn", "nowcoder.com", "nowcoder.net",
    "hirede.com", "51job.com", "dayee.com", "jobs.feishu.cn", "feishu.cn", "talent.alibaba.com",
    "careers.tencent.com", "tencent.com", "bytedance.com", "zhaopin.com", "kanzhun.com", "shixiseng.com",
    "iguopin.com", "acmcoder.com", "saikr.com", "hackerrank.com", "codility.com", "shl.com", "cebglobal.com",
    "talentlens.com", "pymetrics.ai", "hirevue.com", "duomian.com", "mianshibang.com", "mosoteach.cn",
}
# 招聘平台上明显的营销 / 推荐发件前缀：直接判无关，不送大模型
MARKETING_SENDERS = re.compile(r"^(newsletter|marketing|promo|edm|recommend|jobalert|noreply-推荐)@", re.I)

# 主题里出现这些词的邮件，交大模型判断；一个都没有的个人往来邮件直接判无关，节省调用
HINT_WORDS = ("笔试", "面试", "一面", "二面", "三面", "终面", "复面", "群面", "HR面", "hr面", "面谈", "笔面", "测评", "测试", "考试", "网申", "投递", "申请", "简历", "Offer", "offer", "录用", "体检",
              "招聘", "校招", "实习", "宣讲", "岗位", "职位", "候选人", "邀请", "确认", "改期", "取消", "通知", "结果",
              "interview", "assessment", "application", "candidate", "test", "invitation")


def domain_of(sender: str | None) -> str:
    if not sender:
        return ""
    m = re.search(r"@([A-Za-z0-9.-]+)", sender)
    return m.group(1).lower() if m else ""


def in_recruit_list(domain: str) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in RECRUIT_DOMAINS)


def quick_judge(sender: str | None, subject: str | None, body: str | None, ignored: set[str]) -> tuple[bool | None, str]:
    """返回 (结论, 依据)。结论为 None 表示规则判不了。"""
    dom = domain_of(sender)
    addr = (re.search(r"[\w.+-]+@[\w.-]+", sender or "") or [None])[0]
    if addr and addr.lower() in ignored:
        return False, "rule:ignored_sender"
    if sender and MARKETING_SENDERS.search(addr or ""):
        return False, "rule:marketing_sender"
    text = f"{subject or ''}\n{(body or '')[:400]}"
    if not any(w in text for w in HINT_WORDS):
        return False, "rule:no_hint"
    if dom and in_recruit_list(dom):
        return True, "rule:recruit_domain"
    return None, ""
