"""不可归类凭据领域服务。

模型给不出有效候选（服务失败、类别为空、回包中断）时生成凭据，
分析员把凭据上交给离线专员，专员领取后给出唯一可用于纠错的分类。
状态流转的业务判断由 takeover 编排服务负责，本类只声明模块骨架。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class TakeoverVoucherService(BaseModuleService):
    MODULE = "takeover_voucher"
    ENTITY = "不可归类凭据"
    OPERATION_TERM = "撤回凭据"
    LIST_FIELDS = [
        "案例编号", "原文文本", "失败原因", "模型版本", "推理尝试号",
        "待办状态", "领取人", "领取时间", "决定类别", "决定来源",
        "决定时间", "反馈登记编号", "交回时间", "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["案例编号", "失败原因"]
    STATUS_ORDER = ["待处理", "已领取", "已接管决定", "已交回纠错", "已撤回"]
    ACTION_RULES = {"撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
