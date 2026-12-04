"""入场引导单：发放、领单与安装组交回签收。"""
from __future__ import annotations

from typing import Any

from app.services import exhibition_workflow as flow
from app.services.base import BaseModuleService
from app.store import store


class ExhibitGuideService(BaseModuleService):
    MODULE = flow.GUIDE_MODULE
    ENTITY = "入场引导单"
    OPERATION_TERM = "发放引导单"
    ACTION_HOLD = None
    LIST_FIELDS = ["引导单号", "展览名称", "藏品编号", "藏品名称", "展位", "领单组",
                   "发放时间", "领单时间", "签回时间", "签收结果", "备注说明"]
    REQUIRED_FIELDS = ["引导单号", "展览名称", "藏品编号"]
    STATUS_ORDER = ["已发放", "已领单", "已签回", "已作废"]
    ACTION_RULES = {"领单": "已领单", "签回相符": "已签回", "签回不符": "已签回"}
    NEGATIVE_ACTIONS = ["签回不符"]

    def _create_entry(self, values: dict[str, Any]):
        with store.edit(self.MODULE):
            try:
                guide = flow.issue_guide(values)
            except flow.WorkflowError as exc:
                return None, [str(exc)]
            return guide, []

    def _run_action(self, entry_id: int, action: str):
        with store.edit(self.MODULE):
            guide = flow.find_guide(guide_id=entry_id)
            if guide is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            try:
                if action == "领单":
                    flow.receive_guide(guide)
                    return guide, "入场引导单已领单"
                if action == "签回相符":
                    flow.signback_guide(guide, {"签收结果": "相符"})
                    return guide, "入场引导单已签回，签收相符"
                if action == "签回不符":
                    flow.signback_guide(guide, {"签收结果": "不符"})
                    return guide, "入场引导单已签回，签收不符"
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            except flow.WorkflowError as exc:
                return None, str(exc)

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        guide = flow.find_guide(guide_id=entry_id)
        return flow.guide_detail(guide) if guide else None

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        return [flow.guide_detail(row) for row in items], total
