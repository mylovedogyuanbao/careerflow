"""预研 2.3：抽取字段结构初稿（对应 02 §2.3.2），第 3 周正式代码可直接沿用。

约定：
- 不允许多余字段；多余字段 → 整条校验失败。
- 枚举值写错 → 只清空该字段并记一条问题，不让整条失败。
- 时间一律用「中间形式」TimeExpr，原文没写的部分留空，由 timeparse.py 推算。
"""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Stage = Literal["网申", "笔试", "测评", "面试", "体检", "Offer", "其他"]
JobType = Literal["校招", "实习", "未分类"]
NoticeType = Literal["邀请", "改期", "取消", "提醒", "结果", "其他"]
ConfirmMethod = Literal["点链接", "回复邮件", "无需确认"]
Confidence = Literal["高", "中", "低"]
RelUnit = Literal["小时", "天", "工作日", "周"]


class TimeExpr(BaseModel):
    """时间的中间形式。绝对时间填 year…minute；相对时间填 rel_amount + rel_unit（锚点一律为收件时间）。"""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="原文中表示这个时间的片段，照抄")
    year: int | None = Field(None, description="原文写明的年份，没写必须为 null")
    month: int | None = Field(None, ge=1, le=12)
    day: int | None = Field(None, ge=1, le=31)
    weekday: int | None = Field(None, ge=1, le=7, description="原文写明的星期几，周一=1 … 周日=7")
    hour: int | None = Field(None, ge=0, le=23, description="24 小时制")
    minute: int | None = Field(None, ge=0, le=59)
    rel_amount: int | None = Field(None, description="相对时间的数量，如“48小时内”填 48、“明天”填 1、“下周三”填 1")
    rel_unit: RelUnit | None = Field(None, description="相对时间的单位；“下周三”填 周 并同时填 weekday=3")


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str | None = Field(None, description="公司名，按原文写法")
    position: str | None = Field(None, description="岗位名，按原文写法")
    stage: Stage | None = None
    round: str | None = Field(None, description="本环节的轮次名称，按原文简写，如 一面、二面、终面、HR面、群面、第二场笔试；原文没写轮次为 null")
    job_type: JobType | None = Field(None, description="原文写明实习的为 实习，写明某届校招/管培生的为 校招，看不出的为 未分类")
    notice_type: NoticeType | None = None
    start_at: TimeExpr | None = Field(None, description="本次环节的开始时间")
    latest_entry_at: TimeExpr | None = Field(None, description="最晚入场时间")
    end_at: TimeExpr | None = Field(None, description="结束时间，或“需在某时间前完成”的完成截止")
    confirm_method: ConfirmMethod | None = None
    confirm_url: str | None = None
    confirm_deadline: TimeExpr | None = Field(None, description="确认参加的截止时间")
    reschedule_rule: str | None = Field(None, description="改期或顺延规则的原文")
    contact: str | None = Field(None, description="改期联系渠道")
    location: str | None = Field(None, description="线上链接/会议号或线下地址")
    prep_items: list[str] = Field(default_factory=list, description="需要准备或携带的东西")
    evidence: dict[str, str] = Field(default_factory=dict, description="字段名 → 对应的原文片段")
    confidence: Confidence = Field(description="对时间类字段的整体把握")


class Relevance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relevant: bool = Field(description="是否与学生本人的投递流程有关")
    reason: str = Field(description="一句话理由")


ENUM_FIELDS = {
    "stage": get_args(Stage),
    "job_type": get_args(JobType),
    "notice_type": get_args(NoticeType),
    "confirm_method": get_args(ConfirmMethod),
}
TIME_FIELDS = ("start_at", "latest_entry_at", "end_at", "confirm_deadline")


def validate_extraction(raw) -> tuple[Extraction | None, list[str]]:
    """返回 (校验结果, 问题列表)。校验结果为 None 表示整条不合格。"""
    issues: list[str] = []
    if not isinstance(raw, dict):
        return None, ["顶层不是对象"]
    extra = set(raw) - set(Extraction.model_fields)
    if extra:
        return None, [f"多余字段 {sorted(extra)}"]
    missing = set(Extraction.model_fields) - set(raw)
    if missing:  # 只记录，用于统计模型是否遵守“所有字段都写出”；不据此判失败或待核实
        issues.append(f"缺字段 {sorted(missing)}")
    raw = dict(raw)
    for f, allowed in ENUM_FIELDS.items():
        v = raw.get(f)
        if v is not None and v not in allowed:
            issues.append(f"{f} 枚举值无效（{v!r}），已清空")
            raw[f] = None
    if raw.get("confidence") not in get_args(Confidence):
        issues.append(f"confidence 无效（{raw.get('confidence')!r}），按 低 处理")
        raw["confidence"] = "低"
    try:
        return Extraction.model_validate(raw), issues
    except ValidationError as e:
        return None, issues + [f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5]]


def validate_relevance(raw) -> tuple[Relevance | None, list[str]]:
    try:
        return Relevance.model_validate(raw), []
    except ValidationError as e:
        return None, [x["msg"] for x in e.errors()[:3]]
