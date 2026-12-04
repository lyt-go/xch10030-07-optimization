"""保险管理领域服务：保单字段、状态流转，并关联该保单签发的布展回执。

办批单前可以先读这里的 `相关布展回执`，确认原来已进过展位的藏品用的是哪条保险；
回执是签发时的快照，不随保单后续改批而变化。
"""
from __future__ import annotations

from typing import Any

from app.services import exhibition_workflow as flow
from app.services.base import BaseModuleService
from app.store import store


class InsurancePolicyService(BaseModuleService):
    MODULE = "insurance_policy"
    ENTITY = "保单档案"
    OPERATION_TERM = "登记投保"
    ACTION_HOLD = None
    LIST_FIELDS = ["关联文物", "保险公司", "保险金额", "保险期限", "保费金额",
                   "经办人", "投保日期", "备注说明"]
    REQUIRED_FIELDS = ["关联文物", "保险公司", "保险金额"]
    STATUS_ORDER = ["待投保", "已投保", "保障中", "已到期", "理赔中"]
    ACTION_RULES = {"登记投保": "已投保", "续保办理": "保障中", "到期标记": "已到期", "发起理赔": "理赔中"}
    NEGATIVE_ACTIONS = []

    def _describe(self, policy: dict[str, Any]) -> dict[str, Any]:
        policy_id = int(policy.get("id", 0))
        receipts = [flow.receipt_detail(row) for row in store.rows(flow.RECEIPT_MODULE)
                    if int(row.get("保单编号") or 0) == policy_id]
        endorsements = [row for row in store.rows(flow.ENDORSEMENT_MODULE)
                        if int(row.get("保单编号") or 0) == policy_id]
        related_items = [flow.item_detail(row) for row in store.rows(flow.ITEM_MODULE)
                         if _artifact_matches(str(policy.get("关联文物") or ""), row)]
        return {
            **policy,
            "险期有效": flow.period_is_valid(policy.get("保险期限")),
            "相关布展回执": receipts,
            "保险改批": endorsements,
            "关联展品": related_items,
        }

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        policy = store.find(self.MODULE, entry_id)
        return self._describe(policy) if policy else None

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        return [self._describe(row) for row in items], total

    def _run_action(self, entry_id: int, action: str):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action in {"到期标记", "续保办理"} and self._is_used_for_receipt(entry):
            if action == "到期标记":
                valid = flow.period_is_valid(entry.get("保险期限"))
                if valid:
                    return None, "该保单已用于签发布展回执且险期仍有效，请走保险改批而不是直接到期标记"
        return super()._run_action(entry_id, action)

    @staticmethod
    def _is_used_for_receipt(policy: dict[str, Any]) -> bool:
        policy_id = int(policy.get("id", 0))
        return any(int(row.get("保单编号") or 0) == policy_id
                   and row.get("状态") == "已签发"
                   for row in store.rows(flow.RECEIPT_MODULE))


def _artifact_matches(text: str, item: dict[str, Any]) -> bool:
    code = str(item.get("藏品编号") or "")
    name = str(item.get("藏品名称") or "")
    return (code and code in text) or (name and name in text)
