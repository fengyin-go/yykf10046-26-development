"""人工接管专用路由。

通用资源路由（/api/{module}）负责两个新模块的列表、登记、导出和撤回；
涉及跨模块状态流转的接管动作集中在本文件，路由层只做参数接收，
业务判断全部在 TakeoverOrchestrator（services 层）。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas_takeover import (
    ClaimPayload,
    DecisionPayload,
    LateReceiptPayload,
    PredictionPayload,
    TakeoverResult,
)
from app.services.takeover import TakeoverError, orchestrator

router = APIRouter(prefix="/api/takeover", tags=["人工接管"])


def _fail(message: str) -> TakeoverResult:
    return TakeoverResult(ok=False, message=message)


@router.post("/predictions", response_model=TakeoverResult)
def submit_prediction(payload: PredictionPayload) -> TakeoverResult:
    """给原文发预测：无有效候选时自动生成不可归类凭据并保留推理原因。"""
    try:
        data = orchestrator.submit_prediction(
            payload.case_id,
            payload.text,
            model_version=payload.model_version,
            mode=payload.mode,
            force_category=payload.force_category,
        )
    except TakeoverError as exc:
        return _fail(str(exc))
    if data["voucher"] is None:
        message = "模型返回有效候选，已登记回执，无需人工接管"
    else:
        message = f"无有效候选（{data['voucher']['失败原因']}），已生成不可归类凭据"
    return TakeoverResult(ok=True, message=message, data=data)


@router.get("/todos", response_model=TakeoverResult)
def todo_list() -> TakeoverResult:
    """待办：仍在人工环节的凭据，直接展示无有效候选原因与领取事实。"""
    return TakeoverResult(
        ok=True, message="ok", data={"items": orchestrator.todo_list()}
    )


@router.post("/vouchers/{entry_id}/claim", response_model=TakeoverResult)
def claim_voucher(entry_id: int, payload: ClaimPayload) -> TakeoverResult:
    """专员领取凭据：同一凭据只能被领取一次。"""
    try:
        voucher = orchestrator.claim_voucher(entry_id, payload.owner)
    except TakeoverError as exc:
        return _fail(str(exc))
    return TakeoverResult(ok=True, message="凭据已领取，离线专员可继续检验", data={"voucher": voucher})


@router.post("/vouchers/{entry_id}/decision", response_model=TakeoverResult)
def submit_decision(entry_id: int, payload: DecisionPayload) -> TakeoverResult:
    """离线专员填写决定，形成本案例唯一可用于纠错的分类结果。"""
    try:
        voucher = orchestrator.submit_decision(
            entry_id, payload.owner, payload.category, payload.note
        )
    except TakeoverError as exc:
        return _fail(str(exc))
    return TakeoverResult(ok=True, message="离线决定已受理，成为唯一有效分类", data={"voucher": voucher})


@router.post("/vouchers/{entry_id}/late-receipt", response_model=TakeoverResult)
def submit_late_receipt(entry_id: int, payload: LateReceiptPayload) -> TakeoverResult:
    """迟到模型回包：登记在原案例的新尝试号下，不覆盖已生效的有效分类。"""
    try:
        data = orchestrator.submit_late_receipt(
            entry_id,
            mode=payload.mode,
            category=payload.category,
            model_version=payload.model_version,
            raw=payload.raw,
        )
    except TakeoverError as exc:
        return _fail(str(exc))
    message = (
        "迟到回包已采纳为有效分类"
        if data["adopted"]
        else "迟到回包已登记并标记未采纳，原有效分类保持不变"
    )
    return TakeoverResult(ok=True, message=message, data=data)


@router.post("/vouchers/{entry_id}/handback", response_model=TakeoverResult)
def handback(entry_id: int) -> TakeoverResult:
    """交回纠错工作台：从实际采纳的决定接续，重复交回不重复建单。"""
    try:
        data = orchestrator.handback_to_feedback(entry_id)
    except TakeoverError as exc:
        return _fail(str(exc))
    message = (
        "纠错凭证此前已建立，本次直接复用"
        if data["reused"]
        else "已从有效分类接续生成纠错凭证"
    )
    return TakeoverResult(ok=True, message=message, data=data)


@router.get("/vouchers/{entry_id}/trace", response_model=TakeoverResult)
def trace(entry_id: int) -> TakeoverResult:
    """回查凭据全链路：原推理、所有回执（含迟到回包）、未采纳材料、纠错凭证。"""
    try:
        data = orchestrator.trace(entry_id)
    except TakeoverError as exc:
        return _fail(str(exc))
    return TakeoverResult(ok=True, message="ok", data=data)


@router.get("/receipts/by-attempt/{attempt_no}", response_model=TakeoverResult)
def receipt_by_attempt(attempt_no: str) -> TakeoverResult:
    """按推理尝试号回查模型原始回执（路径中的 # 需由调用方编码）。"""
    receipt = orchestrator.find_receipt_by_attempt(attempt_no)
    if receipt is None:
        return _fail(f"未找到推理尝试 {attempt_no} 的模型回执")
    return TakeoverResult(ok=True, message="ok", data={"receipt": receipt})
