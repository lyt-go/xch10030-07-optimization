"""展品布展台账：单件藏品在展览中的到场、签收、布展和回执状态。"""
from __future__ import annotations

from typing import Any

from app.services import exhibition_workflow as flow
from app.services.base import BaseModuleService
from app.store import store


class ExhibitItemService(BaseModuleService):
    MODULE = flow.ITEM_MODULE
    ENTITY = "展品布展记录"
    OPERATION_TERM = "登记展品"
    ACTION_HOLD = None
    LIST_FIELDS = ["展览名称", "藏品编号", "藏品名称", "展位", "到场状态", "到场时间",
                   "签收时间", "布展时间", "回执编号", "备注说明"]
    REQUIRED_FIELDS = ["展览名称", "藏品编号"]
    STATUS_ORDER = ["未到场", "已到场", "已签收", "已布展"]
    ACTION_RULES = {"到场登记": "已到场", "签收登记": "已签收", "确认布展": "已布展"}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]):
        with store.edit(self.MODULE):
            try:
                entry = flow.create_item(values)
            except flow.WorkflowError as exc:
                return None, [str(exc)]
            return entry, []

    def _run_action(self, entry_id: int, action: str):
        with store.edit(self.MODULE):
            item = flow.find_item(item_id=entry_id)
            if item is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            try:
                if action == "到场登记":
                    flow.register_arrival(item)
                elif action == "签收登记":
                    flow.register_signback(item)
                elif action == "确认布展":
                    flow.confirm_placement(item)
                elif action == "签发回执":
                    return flow.issue_receipt({"展品id": entry_id})["receipt"], "展品已签发单件布展回执"
                else:
                    return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            except flow.WorkflowError as exc:
                return None, str(exc)
            return item, f"{self.ENTITY}已{action}"

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        item = flow.find_item(item_id=entry_id)
        return flow.item_detail(item) if item else None

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        return [flow.item_detail(row) for row in items], total
