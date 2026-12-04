"""展览筹划领域服务：展览状态流转，并把单件布展回执汇总成布展名单。

「开始布展」把展览推进到开展状态，但布展名单只由已签发回执构成：
已到展 + 签发时承保有效的藏品才可能进入名单。保险改批不会回写历史回执，
因此开展时发生过的展位与承保记录随后仍然可查。
"""
from __future__ import annotations

from typing import Any

from app.services import exhibition_workflow as flow
from app.services.base import BaseModuleService
from app.store import store


class ExhibitPlanService(BaseModuleService):
    MODULE = "exhibit_plan"
    ENTITY = "展览项目"
    OPERATION_TERM = "提交审批"
    ACTION_HOLD = None
    LIST_FIELDS = ["展览名称", "展览主题", "借展文物", "展览周期", "展厅区域", "策展人", "开展日期", "备注说明"]
    REQUIRED_FIELDS = ["展览名称", "展览主题", "借展文物"]
    STATUS_ORDER = ["筹划中", "已审批", "布展中", "展览中", "已撤展"]
    ACTION_RULES = {"提交审批": "已审批", "审批通过": "布展中", "开始布展": "展览中", "撤展登记": "已撤展"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id: int, action: str):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "开始布展":
            name = str(entry.get("展览名称") or "")
            roster = flow.roster(name)
            if roster["count"] == 0:
                return None, f"展览「{name}」尚无已签发单件布展回执，不能开展"
            entry["布展名单"] = roster["items"]
            entry["布展名单数量"] = roster["count"]
            entry["开展时间"] = flow.now_text()
            entry["status"] = "展览中"
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, f"{self.ENTITY}已开始布展，布展名单 {roster['count']} 件"
        return super()._run_action(entry_id, action)

    def _describe(self, entry: dict[str, Any]) -> dict[str, Any]:
        name = str(entry.get("展览名称") or "")
        summary = flow.exhibition_summary(name)
        return {
            **entry,
            "展品统计": summary,
            "可签发回执": summary["可签发回执"],
            "布展名单": flow.roster(name)["items"],
            "开展回执": [
                flow.receipt_detail(row) for row in store.rows(flow.RECEIPT_MODULE)
                if name in str(row.get("展览名称", "")) and row.get("状态") == "已签发"
            ],
        }

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        return self._describe(entry) if entry else None

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        return [self._describe(row) for row in items], total
