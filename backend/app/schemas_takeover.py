"""人工接管接口的请求/回执契约。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class PredictionPayload(BaseModel):
    case_id: str
    text: str = ""
    model_version: str = "local-text-cls-v1"
    # normal / service_failure / empty_category / interrupted；留空走文本特征判定。
    mode: str | None = None
    force_category: str = ""


class ClaimPayload(BaseModel):
    owner: str


class DecisionPayload(BaseModel):
    owner: str
    category: str
    note: str = ""


class LateReceiptPayload(BaseModel):
    mode: str | None = None
    category: str = ""
    model_version: str = ""
    raw: str = ""


class TakeoverResult(BaseModel):
    ok: bool
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
