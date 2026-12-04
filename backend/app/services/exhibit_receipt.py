"""单件布展回执：只读台账，已签发的回执不可回写。"""
from __future__ import annotations

from typing import Any

from app.services import exhibition_workflow as flow
from app.services.base import BaseModuleService
from app.store import store


class ExhibitReceiptService(BaseModuleService):
    MODULE = flow.RECEIPT_MODULE
    ENTITY = "单件布展回执"
    OPERATION_TERM = "签发回执"
    ACTION_HOLD = None
    LIST_FIELDS = ["回执编号", "展览名称", "藏品编号", "藏品名称", "原展位", "保单编号",
                   "保险公司", "保险金额", "保险期限", "签发时间", "备注说明"]
    REQUIRED_FIELDS = ["展品id"]
    STATUS_ORDER = ["已签发"]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]):
        # 回执必须经 /api/exhibition/receipts 走承保核验后签发，不能直接登记。
        return None, ["布展回执只能由展品记录签发，请使用 /api/exhibition/receipts"]

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        receipt = flow.find_receipt(receipt_id=entry_id)
        return flow.receipt_detail(receipt) if receipt else None

    def _run_action(self, entry_id: int, action: str):
        receipt = flow.find_receipt(receipt_id=entry_id)
        if receipt is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "签发回执":
            return None, "回执一经签发即为快照，请对展品记录执行签发"
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
