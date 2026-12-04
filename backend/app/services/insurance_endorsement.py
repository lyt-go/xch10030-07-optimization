"""保险批单：对已有保单办理改批，保留原回执承保快照。"""
from __future__ import annotations

from typing import Any

from app.services import exhibition_workflow as flow
from app.services.base import BaseModuleService
from app.store import store


class InsuranceEndorsementService(BaseModuleService):
    MODULE = flow.ENDORSEMENT_MODULE
    ENTITY = "保险批单"
    OPERATION_TERM = "办理批单"
    ACTION_HOLD = None
    LIST_FIELDS = ["批单号", "保单编号", "关联文物", "保险公司", "原保险金额",
                   "新保险金额", "原保险期限", "新保险期限", "生效时间", "备注说明"]
    REQUIRED_FIELDS = ["关联文物"]
    STATUS_ORDER = ["已生效", "已撤销"]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]):
        with store.edit(self.MODULE):
            try:
                endorsement = flow.apply_endorsement(values)
            except flow.WorkflowError as exc:
                return None, [str(exc)]
            return endorsement, []
