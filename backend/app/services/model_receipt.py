"""模型回执领域服务。

每一次模型推理尝试都留下回执：正常候选、无候选、失败回包以及人工领取后
才到达的迟到回包。回执永久保留原始报文与推理尝试号，任何迟到回包都能
回查到它所属的那次推理；未被采纳的回包标记为搁置而不是删除。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ModelReceiptService(BaseModuleService):
    MODULE = "model_receipt"
    ENTITY = "模型回执"
    OPERATION_TERM = "撤回回执"
    LIST_FIELDS = [
        "回执编号", "案例编号", "推理尝试号", "模型版本", "回包状态",
        "候选类别", "是否采纳", "所属凭据编号", "原始回执", "到达时间",
        "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["案例编号", "推理尝试号", "回包状态"]
    STATUS_ORDER = ["已登记", "已核对", "已搁置", "已撤回"]
    ACTION_RULES = {"撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
