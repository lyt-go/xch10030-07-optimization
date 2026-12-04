"""展览布展示事务接口：批单、签回、回执核对与布展名单。

路由只负责取参数、开事务和返回回执，业务判断都在
app/services/exhibition_workflow.py 里，符合「状态流转只允许在 services」的约定。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.schemas import ActionResult
from app.services import exhibition_workflow as flow
from app.store import store

router = APIRouter(prefix="/api", tags=["展览布展"])


def _ok(payload: dict[str, Any], message: str, entry: dict[str, Any] | None = None) -> ActionResult:
    return ActionResult(ok=True, message=message, entry=entry, payload=payload)


def _fail(message: str, payload: dict[str, Any] | None = None) -> ActionResult:
    return ActionResult(ok=False, message=message, payload=payload)


@router.get("/exhibition/items")
def list_items(exhibit_name: str | None = Query(default=None)) -> dict[str, Any]:
    """展品布展台账：到场状态、当前承保、引导单与已签发回执。"""
    rows = store.rows(flow.ITEM_MODULE)
    if exhibit_name:
        rows = [row for row in rows if exhibit_name in str(row.get("展览名称", ""))]
    return {"items": [flow.item_detail(row) for row in rows], "total": len(rows)}


@router.get("/exhibition/items/{item_id}")
def item_detail(item_id: int) -> dict[str, Any]:
    item = flow.find_item(item_id=item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"展品 {item_id} 不存在")
    return flow.item_detail(item)


@router.get("/exhibition/roster")
def roster(exhibit_name: str | None = Query(default=None)) -> dict[str, Any]:
    """布展名单：只包含已到展且已按有效承保签发回执的藏品。"""
    return flow.roster(exhibit_name)


@router.get("/exhibition/coverage-audit")
def coverage_audit(artifact_code: str | None = Query(default=None),
                   exhibit_name: str | None = Query(default=None)) -> dict[str, Any]:
    """回执与保险改批并排核对：签发时的承保快照 + 之后的批单。"""
    return flow.coverage_audit(artifact_code, exhibit_name)


@router.get("/exhibition/guides/{guide_ref}")
def guide_detail(guide_ref: str) -> dict[str, Any]:
    """按引导单号或 id 查阅引导单、当前有效承保与后续布展凭据。"""
    guide = flow.find_guide(guide_id=int(guide_ref)) if guide_ref.isdigit() else None
    if guide is None:
        guide = flow.find_guide(guide_code=guide_ref)
    if guide is None:
        raise HTTPException(status_code=404, detail=f"引导单 {guide_ref} 不存在")
    return flow.guide_detail(guide)


@router.get("/exhibition/receipts/{receipt_ref}")
def receipt_detail(receipt_ref: str) -> dict[str, Any]:
    """调阅已签发回执；快照里的原展位与承保明细不会因改批而改变。"""
    receipt = flow.find_receipt(receipt_id=int(receipt_ref)) if receipt_ref.isdigit() else None
    if receipt is None:
        receipt = flow.find_receipt(receipt_code=receipt_ref)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"回执 {receipt_ref} 不存在")
    return flow.receipt_detail(receipt)


@router.post("/exhibition/receipts", response_model=ActionResult)
def issue_receipt(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """签发单件布展回执：已到展、签收相符、签发时承保有效，缺一不可。"""
    values = payload.get("values", payload) or {}
    try:
        with store.edit_many([flow.ITEM_MODULE, flow.RECEIPT_MODULE, flow.GUIDE_MODULE]):
            result = flow.issue_receipt(values)
    except flow.WorkflowError as exc:
        return _fail(str(exc))
    receipt = result["receipt"]
    message = ("该展品已有已签发回执，返回原回执" if result.get("duplicated")
               else f"已签发单件布展回执 {receipt.get('回执编号')}")
    return _ok(result, message, receipt)


@router.post("/exhibition/guides/{guide_ref}/signback", response_model=ActionResult)
def signback_guide(guide_ref: str, payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """安装组凭旧引导单交回签收，并取得可继续办理布展的凭据。"""
    values = payload.get("values", payload) or {}
    with store.edit_many([flow.GUIDE_MODULE, flow.ITEM_MODULE,
                          flow.CREDENTIAL_MODULE, flow.POLICY_MODULE]):
        guide = flow.find_guide(guide_id=int(guide_ref)) if guide_ref.isdigit() else None
        if guide is None:
            guide = flow.find_guide(guide_code=guide_ref)
        if guide is None:
            return _fail(f"引导单 {guide_ref} 不存在")
        try:
            result = flow.signback_guide(guide, values)
        except flow.WorkflowError as exc:
            return _fail(str(exc))
    return _ok(result, "引导单已签回，已发放后续布展凭据", result["credential"])


@router.post("/exhibition/endorsements", response_model=ActionResult)
def apply_endorsement(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """保险改批：新批单生效，历史回执不动。"""
    values = payload.get("values", payload) or {}
    try:
        with store.edit_many([flow.ENDORSEMENT_MODULE, flow.POLICY_MODULE]):
            endorsement = flow.apply_endorsement(values)
    except flow.WorkflowError as exc:
        return _fail(str(exc))
    return _ok({"endorsement": endorsement}, f"保险批单 {endorsement['批单号']} 已生效", endorsement)


@router.post("/exhibition/endorsements/signback", response_model=ActionResult)
def endorsement_with_signback(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """保险改批与安装组签回同时提交：一个事务里两件事同时生效或同时回滚。"""
    values = payload.get("values", payload) or {}
    try:
        with store.edit_many([flow.ENDORSEMENT_MODULE, flow.POLICY_MODULE,
                              flow.GUIDE_MODULE, flow.ITEM_MODULE,
                              flow.CREDENTIAL_MODULE]):
            result = flow.submit_endorsement_with_signback(values)
    except flow.WorkflowError as exc:
        return _fail(str(exc))
    return _ok(result, f"批单与签回已同时提交（批单 {result['endorsement']['批单号']}）",
               result["credential"])
