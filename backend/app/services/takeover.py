"""人工接管编排服务。

模型给不出有效候选时的完整领域流程都在这里，路由层不做业务判断：

1. 提交预测：每次推理先落一张模型回执；无有效候选时再生成不可归类凭据，
   凭据必须保留模型给不出候选的原始原因。
2. 专员领取：凭据同一时刻只能被一人领取，领取事实（人、时间、原回执）留在凭据上。
3. 离线决定 / 迟到回包：两条确认路径并发到达时，先提交的决定成为唯一有效分类，
   后到的材料只登记不采纳，并写明未采纳原因。
4. 交回纠错工作台：从实际被采纳的决定接续生成纠错反馈，重复交回不重复建单，
   凭据保留曾受理的全部证据。
5. 回查：人工领取后的任何模型回包都挂在原推理尝试号下，可按凭据或尝试号追溯。

注意：store.edit 每次打开独立连接并 BEGIN IMMEDIATE，不能嵌套；跨模块写入
一律拆成顺序提交的独立事务，状态判断集中在凭据事务内完成。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.store import store

# 模型回包的三种失败形态 + 正常形态。
STATE_NORMAL = "正常候选"
STATE_SERVICE_FAILURE = "服务失败"
STATE_EMPTY_CATEGORY = "类别为空"
STATE_INTERRUPTED = "回包中断"
NO_CANDIDATE_STATES = {STATE_SERVICE_FAILURE, STATE_EMPTY_CATEGORY, STATE_INTERRUPTED}

FAILURE_REASONS = {
    STATE_SERVICE_FAILURE: "模型服务调用失败，未产生有效候选",
    STATE_EMPTY_CATEGORY: "模型回包类别为空，无有效候选",
    STATE_INTERRUPTED: "模型回包中断，候选列表不完整，无有效候选",
}

# 凭据状态机。
VOUCHER_PENDING = "待处理"
VOUCHER_CLAIMED = "已领取"
VOUCHER_DECIDED = "已接管决定"
VOUCHER_HANDED_BACK = "已交回纠错"
VOUCHER_WITHDRAWN = "已撤回"

# 回执采纳标记。
ADOPT_PENDING = "未处理"
ADOPT_ADOPTED = "已采纳"
ADOPT_REJECTED = "未采纳"

DEFAULT_MODEL_VERSION = "local-text-cls-v1"

# 极简本地"模型"：正常文本按关键词给出候选，失败由 mode 或文本特征触发。
_KEYWORD_CATEGORY = [
    (("账单", "费用", "扣费"), "账务咨询"),
    (("登录", "密码", "账号"), "账号登录"),
    (("退款", "退货", "售后"), "退款售后"),
    (("投诉", "态度", "举报"), "投诉建议"),
]


class TakeoverError(Exception):
    """业务校验失败，消息可直接展示给工作台。"""


class TakeoverOrchestrator:
    # ------------------------------------------------------------------ 预测

    def submit_prediction(
        self,
        case_id: str,
        text: str,
        *,
        model_version: str = DEFAULT_MODEL_VERSION,
        mode: str | None = None,
        force_category: str = "",
    ) -> dict[str, Any]:
        """模拟一次模型推理：先落回执，无候选时再落不可归类凭据。"""
        case_id = str(case_id or "").strip()
        if not case_id:
            raise TakeoverError("案例编号不能为空")
        text = str(text or "")
        state, candidates, raw_packet = self._classify(text, mode, force_category)
        arrived_at = self._now()

        # 回执先落库，尝试号按该案例已有回执数生成，任何回包都可按尝试号回查。
        receipt = self._insert_receipt(
            case_id=case_id,
            model_version=model_version,
            state=state,
            candidates=candidates,
            raw_packet=raw_packet,
            arrived_at=arrived_at,
            owner="模型服务",
        )
        result: dict[str, Any] = {"receipt": receipt, "voucher": None}

        if state in NO_CANDIDATE_STATES:
            voucher = self._insert_voucher(
                case_id=case_id,
                text=text,
                state=state,
                model_version=model_version,
                attempt_no=receipt["推理尝试号"],
                receipt_no=receipt["回执编号"],
                raw_packet=raw_packet,
                arrived_at=arrived_at,
            )
            # 回写凭据归属，回执与凭据双向可查。
            self._bind_receipt(receipt["id"], voucher["登记编号"], ADOPT_PENDING)
            receipt["所属凭据编号"] = voucher["登记编号"]
            result["voucher"] = voucher
        return result

    def _classify(
        self, text: str, mode: str | None, force_category: str
    ) -> tuple[str, list[str], dict[str, Any]]:
        """返回 (回包状态, 候选列表, 原始回包)。失败时候选列表必为空。"""
        explicit = {
            "service_failure": STATE_SERVICE_FAILURE,
            "empty_category": STATE_EMPTY_CATEGORY,
            "interrupted": STATE_INTERRUPTED,
            "normal": STATE_NORMAL,
        }.get((mode or "").strip().lower())

        if explicit is None:
            if not text.strip():
                explicit = STATE_EMPTY_CATEGORY
            elif "服务失败" in text or "service unavailable" in text.lower():
                explicit = STATE_SERVICE_FAILURE
            elif "中断" in text or "截断" in text:
                explicit = STATE_INTERRUPTED
            elif "无法归类" in text or "不可归类" in text:
                explicit = STATE_EMPTY_CATEGORY
            else:
                explicit = STATE_NORMAL

        candidates: list[str] = []
        if explicit == STATE_NORMAL:
            if force_category.strip():
                candidates = [force_category.strip()]
            else:
                for keywords, category in _KEYWORD_CATEGORY:
                    if any(word in text for word in keywords):
                        candidates = [category]
                        break
                if not candidates:
                    candidates = ["其他咨询"]
        raw_packet = {
            "mode": mode or "auto",
            "text": text,
            "state": explicit,
            "candidates": candidates,
        }
        return explicit, candidates, raw_packet

    # ------------------------------------------------------------------ 领取

    def claim_voucher(self, entry_id: int, owner: str) -> dict[str, Any]:
        """专员领取凭据：已被领取的凭据不能二次领取（BEGIN IMMEDIATE 串行化）。"""
        owner = str(owner or "").strip()
        if not owner:
            raise TakeoverError("领取人不能为空")
        with store.edit("takeover_voucher"):
            voucher = store.find("takeover_voucher", entry_id)
            if voucher is None:
                raise TakeoverError(f"不可归类凭据 {entry_id} 不存在或已归档")
            if voucher["status"] == VOUCHER_WITHDRAWN:
                raise TakeoverError("凭据已撤回，不能领取")
            if voucher["status"] in (VOUCHER_DECIDED, VOUCHER_HANDED_BACK):
                raise TakeoverError("案例已存在有效分类，无需再领取")
            if voucher.get("领取人") and voucher["status"] != VOUCHER_PENDING:
                raise TakeoverError(
                    f"凭据已由 {voucher['领取人']} 于 {voucher['领取时间']} 领取，不能重复领取"
                )
            now = self._now()
            voucher["领取人"] = owner
            voucher["领取时间"] = now
            voucher["status"] = VOUCHER_CLAIMED
            voucher["待办状态"] = f"已由{owner}领取，离线复核中"
            voucher["受理证据"] = self._evidence_text(voucher, now, owner)
            return dict(voucher)

    # ------------------------------------------------------------- 离线决定

    def submit_decision(
        self, entry_id: int, owner: str, category: str, note: str = ""
    ) -> dict[str, Any]:
        """离线专员填写决定：必须先领取；已有有效分类时不再受理第二个决定。"""
        owner = str(owner or "").strip()
        category = str(category or "").strip()
        if not owner:
            raise TakeoverError("复核人员不能为空")
        if not category:
            raise TakeoverError("最终类别不能为空")
        with store.edit("takeover_voucher"):
            voucher = store.find("takeover_voucher", entry_id)
            self._require_open_voucher(voucher, entry_id)
            if voucher["status"] in (VOUCHER_DECIDED, VOUCHER_HANDED_BACK):
                raise TakeoverError(
                    f"案例已存在有效分类（{voucher.get('决定来源')}："
                    f"{voucher.get('决定类别')}），不再受理第二个决定"
                )
            if voucher["status"] == VOUCHER_PENDING:
                raise TakeoverError("凭据尚未被领取，需先领取再填写离线决定")
            if voucher.get("领取人") and voucher["领取人"] != owner:
                raise TakeoverError(
                    f"凭据由 {voucher['领取人']} 领取，{owner} 不能代为决定"
                )
            self._apply_decision(voucher, category, "人工接管", owner, note)
            voucher_no = voucher["登记编号"]
            snapshot = dict(voucher)
        # 人工决定生效后，挂在该凭据下仍未处理的模型回执明确标记为未采纳。
        self._mark_attempts_rejected(voucher_no, keep_id=-1)
        return snapshot

    def submit_late_receipt(
        self,
        entry_id: int,
        *,
        mode: str | None = None,
        category: str = "",
        model_version: str = "",
        raw: str = "",
    ) -> dict[str, Any]:
        """人工领取后模型回包才到达：回包始终挂原尝试号，只登记不覆盖既有决定。"""
        voucher = store.find("takeover_voucher", entry_id)
        self._require_open_voucher(voucher, entry_id)
        case_id = voucher["案例编号"]
        version = model_version.strip() or voucher["模型版本"]

        # 迟到回包是该案例的下一次推理尝试；凭据上的首尝试号保持不变。
        submitted = self.submit_prediction(
            case_id,
            raw or voucher["原文文本"],
            model_version=version,
            mode=mode,
            force_category=category,
        )
        late_receipt = submitted["receipt"]
        self._annotate_receipt(late_receipt["id"], "人工领取后到达的迟到回包")
        late_receipt["附注"] = self._join_text(
            late_receipt.get("附注"), "人工领取后到达的迟到回包"
        )
        # 若迟到回包本身仍无候选，submit_prediction 已另开新凭据；本凭据不与它合并。
        if submitted["voucher"] is not None:
            self._annotate_receipt(late_receipt["id"], "迟到回包仍无有效候选")

        adopted = False
        with store.edit("takeover_voucher"):
            voucher = store.find("takeover_voucher", entry_id)
            self._require_open_voucher(voucher, entry_id)
            if (
                voucher["status"] == VOUCHER_PENDING
                and late_receipt["回包状态"] == STATE_NORMAL
                and late_receipt["候选类别"]
            ):
                # 专员尚未领取，迟到回包带回了有效候选：模型成为有效分类来源。
                self._apply_decision(
                    voucher,
                    late_receipt["候选类别"].split("、")[0],
                    "迟到模型回包",
                    "模型服务",
                    f"采纳迟到回执 {late_receipt['回执编号']}",
                )
                adopted = True
            else:
                # 离线专员的决定已发出（或回包仍无候选）：只保留一次有效分类。
                reason = (
                    f"案例已采纳「{voucher.get('决定来源')}」的有效分类，迟到回包不再覆盖"
                    if voucher.get("决定类别")
                    else "迟到回包仍无有效候选，维持人工接管"
                )
                voucher["未采纳材料"] = self._join_text(
                    voucher.get("未采纳材料"),
                    f"{late_receipt['回执编号']}（{late_receipt['回包状态']}）：{reason}",
                )
            snapshot = dict(voucher)

        # 跨模块回执采纳/搁置在凭据事务提交后单独执行，避免嵌套连接。
        if adopted:
            self._bind_receipt(late_receipt["id"], snapshot["登记编号"], ADOPT_ADOPTED)
            late_receipt["是否采纳"] = ADOPT_ADOPTED
            # 模型回包被采纳时，同凭据下首次失败回执仍标注为未采纳材料。
            self._mark_attempts_rejected(snapshot["登记编号"], keep_id=late_receipt["id"])
        else:
            self._bind_receipt(late_receipt["id"], snapshot["登记编号"], ADOPT_REJECTED)
            late_receipt["是否采纳"] = ADOPT_REJECTED

        return {
            "adopted": adopted,
            "receipt": late_receipt,
            "voucher": self.get_voucher(entry_id),
        }

    def _apply_decision(
        self,
        voucher: dict[str, Any],
        category: str,
        source: str,
        operator: str,
        note: str,
    ) -> None:
        """只改凭据对象（处于凭据事务内）；回执状态由调用方在独立事务处理。"""
        now = self._now()
        voucher["决定类别"] = category
        voucher["决定来源"] = source
        voucher["决定时间"] = now
        voucher["决定人员"] = operator
        voucher["status"] = VOUCHER_DECIDED
        voucher["pending"] = False
        voucher["abnormal"] = False
        voucher["待办状态"] = f"已形成有效分类（{source}：{category}），待交回纠错工作台"
        voucher["受理证据"] = self._join_text(
            voucher.get("受理证据"),
            f"{now} {source}出具决定「{category}」，操作人：{operator}",
        )
        if note:
            voucher["附注"] = self._join_text(voucher.get("附注"), note)

    def _mark_attempts_rejected(self, voucher_no: str, *, keep_id: int) -> None:
        """把同凭据下仍未处理的模型回执标记为未采纳（keep_id 对应的已采纳回执保留）。"""
        rejected: list[str] = []
        with store.edit("model_receipt"):
            for receipt in store.rows("model_receipt"):
                if receipt.get("所属凭据编号") != voucher_no:
                    continue
                if receipt["id"] == keep_id:
                    continue
                if receipt["是否采纳"] == ADOPT_PENDING:
                    receipt["是否采纳"] = ADOPT_REJECTED
                    receipt["status"] = "已搁置"
                    receipt["pending"] = False
                    reason = "有效分类已由其他路径形成，该模型材料未采纳"
                    receipt["附注"] = self._join_text(receipt.get("附注"), reason)
                    rejected.append(f"{receipt['回执编号']}（{receipt['回包状态']}）：{reason}")
        if rejected:
            with store.edit("takeover_voucher"):
                voucher = next(
                    row for row in store.rows("takeover_voucher")
                    if row["登记编号"] == voucher_no
                )
                voucher["未采纳材料"] = self._join_text(
                    voucher.get("未采纳材料"), " | ".join(rejected)
                )

    # ------------------------------------------------------------- 交回纠错

    def handback_to_feedback(self, entry_id: int) -> dict[str, Any]:
        """从实际被采纳的决定接续生成纠错反馈；重复交回不重复建单（幂等）。"""
        voucher = store.find("takeover_voucher", entry_id)
        self._require_open_voucher(voucher, entry_id)
        existing_no = voucher.get("反馈登记编号")
        if existing_no:
            # 先前已领取并交回的处理凭证只返回，不重复建立。
            existing = self._find_feedback(existing_no)
            return {"voucher": dict(voucher), "feedback": existing, "reused": True}
        if voucher["status"] in (VOUCHER_PENDING, VOUCHER_CLAIMED):
            raise TakeoverError("凭据尚未形成有效分类，无法交回纠错工作台")

        category = voucher["决定类别"]
        source = voucher.get("决定来源", "")
        now = self._now()
        feedback = self._insert_feedback(voucher, category, source, now)

        with store.edit("takeover_voucher"):
            voucher = store.find("takeover_voucher", entry_id)
            voucher["反馈登记编号"] = feedback["登记编号"]
            voucher["交回时间"] = now
            voucher["status"] = VOUCHER_HANDED_BACK
            voucher["pending"] = False
            voucher["待办状态"] = f"已交回纠错工作台，纠错凭证 {feedback['登记编号']}"
            voucher["受理证据"] = self._join_text(
                voucher.get("受理证据"),
                f"{now} 交回纠错工作台，纠错凭证 {feedback['登记编号']}",
            )
            snapshot = dict(voucher)
        return {"voucher": snapshot, "feedback": feedback, "reused": False}

    def _insert_feedback(
        self, voucher: dict[str, Any], category: str, source: str, now: str
    ) -> dict[str, Any]:
        with store.edit("feedback"):
            rows = store.rows("feedback")
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            feedback_no = f"FEED-T{new_id:04d}"
            entry = {
                "id": new_id,
                "status": "待确认",
                "pending": True,
                "abnormal": False,
                # 纠错工作台沿用预测编号字段承接原推理尝试号，保证链路可回查。
                "预测编号": voucher["推理尝试号"],
                "错误说明": (
                    f"案例 {voucher['案例编号']} 模型无有效候选"
                    f"（{voucher['失败原因']}），由{source}接管"
                ),
                "正确类别": category,
                "纠正日期": now[:10],
                "登记编号": feedback_no,
                "负责人": voucher.get("领取人") or "离线专员",
                "附注": self._join_text(
                    f"来源凭据 {voucher['登记编号']}；决定来源：{source}",
                    voucher.get("受理证据", ""),
                ),
                "关联凭据编号": voucher["登记编号"],
                "决定来源": source,
            }
            rows.append(entry)
            return dict(entry)

    def _find_feedback(self, feedback_no: str) -> dict[str, Any] | None:
        for row in store.rows("feedback"):
            if row.get("登记编号") == feedback_no:
                return dict(row)
        return None

    # ------------------------------------------------------------------ 回查

    def todo_list(self) -> list[dict[str, Any]]:
        """分析员/专员待办：只看仍在人工环节的凭据，首屏即展示无有效候选原因。"""
        rows = store.rows("takeover_voucher")
        return [
            dict(row)
            for row in rows
            if row["status"] in (VOUCHER_PENDING, VOUCHER_CLAIMED)
        ]

    def trace(self, entry_id: int) -> dict[str, Any]:
        """凭据全链路：原始推理、领取事实、有效分类、未采纳材料、纠错凭证。"""
        voucher = store.find("takeover_voucher", entry_id)
        if voucher is None:
            raise TakeoverError(f"不可归类凭据 {entry_id} 不存在或已归档")
        receipts = [
            dict(row)
            for row in store.rows("model_receipt")
            if row.get("案例编号") == voucher["案例编号"]
        ]
        receipts.sort(key=lambda row: str(row.get("推理尝试号", "")))
        feedback = None
        if voucher.get("反馈登记编号"):
            feedback = self._find_feedback(voucher["反馈登记编号"])
        return {
            "voucher": dict(voucher),
            "receipts": receipts,
            "feedback": feedback,
            "effective_decision": (
                {
                    "类别": voucher.get("决定类别", ""),
                    "来源": voucher.get("决定来源", ""),
                    "时间": voucher.get("决定时间", ""),
                }
                if voucher.get("决定类别")
                else None
            ),
        }

    def find_receipt_by_attempt(self, attempt_no: str) -> dict[str, Any] | None:
        """按推理尝试号回查模型原始回执（人工领取后的迟到回包同样可查）。"""
        for row in store.rows("model_receipt"):
            if row.get("推理尝试号") == attempt_no:
                return dict(row)
        return None

    def get_voucher(self, entry_id: int) -> dict[str, Any]:
        voucher = store.find("takeover_voucher", entry_id)
        if voucher is None:
            raise TakeoverError(f"不可归类凭据 {entry_id} 不存在或已归档")
        return dict(voucher)

    # ------------------------------------------------------------- 仓储辅助

    def _insert_receipt(
        self,
        *,
        case_id: str,
        model_version: str,
        state: str,
        candidates: list[str],
        raw_packet: dict[str, Any],
        arrived_at: str,
        owner: str,
    ) -> dict[str, Any]:
        with store.edit("model_receipt"):
            rows = store.rows("model_receipt")
            attempt_index = sum(1 for row in rows if row.get("案例编号") == case_id) + 1
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            receipt_no = f"MRCP-{new_id:04d}"
            attempt_no = f"{case_id}#ATT-{attempt_index}"
            raw_packet = {**raw_packet, "回执编号": receipt_no, "推理尝试号": attempt_no}
            entry = {
                "id": new_id,
                "status": "已登记",
                "pending": state in NO_CANDIDATE_STATES,
                "abnormal": state in NO_CANDIDATE_STATES,
                "回执编号": receipt_no,
                "案例编号": case_id,
                "推理尝试号": attempt_no,
                "模型版本": model_version,
                "回包状态": state,
                "候选类别": "、".join(candidates),
                "是否采纳": ADOPT_PENDING,
                "所属凭据编号": "",
                "原始回执": json.dumps(raw_packet, ensure_ascii=False),
                "到达时间": arrived_at,
                "登记编号": receipt_no,
                "负责人": owner,
                "附注": FAILURE_REASONS.get(state, "模型返回有效候选"),
            }
            rows.append(entry)
            return dict(entry)

    def _bind_receipt(self, receipt_id: int, voucher_no: str, adopted: str) -> None:
        with store.edit("model_receipt"):
            for row in store.rows("model_receipt"):
                if row["id"] == receipt_id:
                    row["所属凭据编号"] = voucher_no
                    row["是否采纳"] = adopted
                    if adopted == ADOPT_ADOPTED:
                        row["status"] = "已核对"
                        row["pending"] = False
                    elif adopted == ADOPT_REJECTED:
                        row["status"] = "已搁置"
                        row["pending"] = False

    def _annotate_receipt(self, receipt_id: int, note: str) -> None:
        with store.edit("model_receipt"):
            for row in store.rows("model_receipt"):
                if row["id"] == receipt_id:
                    row["附注"] = self._join_text(row.get("附注"), note)

    def _insert_voucher(
        self,
        *,
        case_id: str,
        text: str,
        state: str,
        model_version: str,
        attempt_no: str,
        receipt_no: str,
        raw_packet: dict[str, Any],
        arrived_at: str,
    ) -> dict[str, Any]:
        with store.edit("takeover_voucher"):
            rows = store.rows("takeover_voucher")
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            voucher_no = f"TVCH-{new_id:04d}"
            entry = {
                "id": new_id,
                "status": VOUCHER_PENDING,
                "pending": True,
                "abnormal": True,
                "案例编号": case_id,
                "原文文本": text,
                "失败原因": FAILURE_REASONS[state],
                "回包状态": state,
                "模型版本": model_version,
                "推理尝试号": attempt_no,
                "原始回执编号": receipt_no,
                "待办状态": "无有效候选，等待人工接管",
                "领取人": "",
                "领取时间": "",
                "决定类别": "",
                "决定来源": "",
                "决定人员": "",
                "决定时间": "",
                "未采纳材料": "",
                "受理证据": (
                    f"{arrived_at} 模型推理 {attempt_no} 回执 {receipt_no} 无有效候选"
                    f"（{state}），原始回包已留存"
                ),
                "反馈登记编号": "",
                "交回时间": "",
                "登记编号": voucher_no,
                "负责人": "待分配",
                "附注": json.dumps(raw_packet, ensure_ascii=False),
            }
            rows.append(entry)
            return dict(entry)

    def _require_open_voucher(
        self, voucher: dict[str, Any] | None, entry_id: int
    ) -> None:
        if voucher is None:
            raise TakeoverError(f"不可归类凭据 {entry_id} 不存在或已归档")
        if voucher["status"] == VOUCHER_WITHDRAWN:
            raise TakeoverError("凭据已撤回，流程已终止")

    def _evidence_text(self, voucher: dict[str, Any], now: str, owner: str) -> str:
        return self._join_text(
            voucher.get("受理证据", ""),
            (
                f"{now} {owner} 领取凭据并接管离线复核；"
                f"模型无法归类原因：{voucher['失败原因']}；"
                f"原推理尝试：{voucher['推理尝试号']}，原回执：{voucher['原始回执编号']}"
            ),
        )

    @staticmethod
    def _join_text(existing: Any, extra: str) -> str:
        existing = str(existing or "").strip()
        extra = str(extra or "").strip()
        if existing and extra:
            return f"{existing} | {extra}"
        return existing or extra

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")


orchestrator = TakeoverOrchestrator()
