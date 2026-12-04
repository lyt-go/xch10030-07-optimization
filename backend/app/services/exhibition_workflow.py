"""展览布展工作流：到场、引导单、签收、承保核验与单件布展回执。

业务流程按「藏品」而不是按「展览」推进：

1. 入场引导单由策展人发给外场安装组，安装组凭单领件并交回签收；
2. 藏品到场并完成签收后，策展人按「签发时刻」的承保范围为每一件藏品
   签发单件布展回执；
3. 回执保存原展位与当时承保明细的快照，之后保险改批只产生新的批单，
   不会回写已签发回执；
4. 保险批改与安装组签回可以在同一个事务里提交，任一校验失败则两者都不落库；
5. 只有「已到展」且「签发时承保有效」的藏品才会出现在布展名单里。

本文件只放领域规则；HTTP 分派在 app/routers/exhibition.py，通用资源接口
通过本文件末尾的几个薄服务复用同一套判断。
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
from typing import Any

from app.store import store

# 保单处于这些状态时才可能形成有效承保。
ACTIVE_POLICY_STATUSES = {"已投保", "保障中"}
# 视为「已到展」的展品状态。
ARRIVED_STATUSES = {"已到场", "已签收", "已布展", "已展陈"}
# 保险期限里表示「没有有效期」的写法。
INVALID_PERIOD_WORDS = {"", "待定", "无效", "作废", "未生效", "n/a", "none", "-"}

ITEM_MODULE = "exhibit_item"
GUIDE_MODULE = "exhibit_guide"
RECEIPT_MODULE = "exhibit_receipt"
CREDENTIAL_MODULE = "exhibit_credential"
ENDORSEMENT_MODULE = "insurance_endorsement"
POLICY_MODULE = "insurance_policy"


class WorkflowError(Exception):
    """业务校验失败；在事务中抛出时整次提交回滚。"""


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def parse_period(text: Any) -> tuple[date, date] | None:
    """解析「2026-09-15至2027-01-15」一类保险期限。"""
    if text is None:
        return None
    value = str(text).strip().replace(" ", "")
    if value.casefold() in INVALID_PERIOD_WORDS:
        return None
    separator = "至" if "至" in value else ("~" if "~" in value else None)
    if not separator:
        return None
    left, _, right = value.partition(separator)
    try:
        start = datetime.strptime(left, "%Y-%m-%d").date()
        end = datetime.strptime(right, "%Y-%m-%d").date()
    except ValueError:
        return None
    if start > end:
        return None
    return start, end


def period_is_valid(period_text: Any, as_of: date | None = None) -> bool:
    bounds = parse_period(period_text)
    if bounds is None:
        return False
    as_of = as_of or date.today()
    return bounds[0] <= as_of <= bounds[1]


def _next_id(module: str) -> int:
    rows = store.rows(module)
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _next_code(module: str, prefix: str) -> str:
    rows = store.rows(module)
    return f"{prefix}-{date.today():%Y}-{len(rows) + 1:04d}"


def _artifact_matches(text: Any, item: dict[str, Any]) -> bool:
    haystack = str(text or "")
    code = str(item.get("藏品编号") or "").strip()
    name = str(item.get("藏品名称") or "").strip()
    if code:
        # 编号必须整段匹配，避免 ARTI-0001 误配 ARTI-00010。
        for part in haystack.replace("、", " ").replace("，", " ").split():
            if part == code:
                return True
        if code in haystack and not any(
            ch.isdigit() for ch in haystack.split(code, 1)[1][:1]
        ):
            return True
    if name and name in haystack:
        return True
    return False


def find_item(item_id: int | None = None, artifact_code: str | None = None,
              exhibit_name: str | None = None) -> dict[str, Any] | None:
    items = store.rows(ITEM_MODULE)
    if item_id is not None:
        return next((row for row in items if int(row.get("id", 0)) == int(item_id)), None)
    if artifact_code:
        for row in items:
            text = f"{row.get('藏品编号', '')} {row.get('藏品名称', '')}"
            if str(artifact_code) in text:
                if exhibit_name and exhibit_name not in str(row.get("展览名称", "")):
                    continue
                return row
    return None


def find_guide(guide_id: int | None = None, guide_code: str | None = None) -> dict[str, Any] | None:
    guides = store.rows(GUIDE_MODULE)
    if guide_id is not None:
        return next((row for row in guides if int(row.get("id", 0)) == int(guide_id)), None)
    if guide_code:
        return next((row for row in guides if str(row.get("引导单号")) == str(guide_code)), None)
    return None


def find_receipt(receipt_id: int | None = None, receipt_code: str | None = None) -> dict[str, Any] | None:
    receipts = store.rows(RECEIPT_MODULE)
    if receipt_id is not None:
        return next((row for row in receipts if int(row.get("id", 0)) == int(receipt_id)), None)
    if receipt_code:
        return next((row for row in receipts if str(row.get("回执编号")) == str(receipt_code)), None)
    return None


def policy_for_item(item: dict[str, Any], policies: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """按藏品编号/名称找出所有候选保单。"""
    policies = policies if policies is not None else store.rows(POLICY_MODULE)
    return [row for row in policies if _artifact_matches(row.get("关联文物"), item)]


def evaluate_coverage(item: dict[str, Any], as_of: date | None = None,
                      policies: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """给出签发/布展时刻的承保核验结果。

    「有效」= 保单状态可承保 + 保险期限覆盖核验日期 + 保单确实指向该藏品。
    返回第一份有效保单作为采用保单，同时保留全部候选的核验明细以便审计。
    """
    as_of = as_of or date.today()
    candidates = policy_for_item(item, policies)
    # 有效保单里优先采用险期开始最晚的一份（最近一次投保/批改的结果），
    # 同一天再按编号取较大者；这样多份保单并存时结果仍然是确定的。
    def _rank(policy: dict[str, Any]) -> tuple:
        bounds = parse_period(policy.get("保险期限"))
        return (bounds[0] if bounds else date.min, int(policy.get("id", 0)))

    checks: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None
    for policy in candidates:
        status = str(policy.get("status") or "")
        period_valid = period_is_valid(policy.get("保险期限"), as_of)
        valid = status in ACTIVE_POLICY_STATUSES and period_valid
        check = {
            "保单编号": policy.get("id"),
            "关联文物": policy.get("关联文物"),
            "保险公司": policy.get("保险公司"),
            "保险金额": policy.get("保险金额"),
            "保险期限": policy.get("保险期限"),
            "保单状态": status,
            "险期有效": period_valid,
            "核验日期": as_of.isoformat(),
            "有效": valid,
            "采用": False,
        }
        checks.append(check)

    valid_policies = [policy for policy in candidates
                      if str(policy.get("status") or "") in ACTIVE_POLICY_STATUSES
                      and period_is_valid(policy.get("保险期限"), as_of)]
    if valid_policies:
        chosen = max(valid_policies, key=_rank)
        for check in checks:
            if int(check["保单编号"]) == int(chosen.get("id", 0)):
                check["采用"] = True
    result = {
        "藏品编号": item.get("藏品编号"),
        "藏品名称": item.get("藏品名称"),
        "核验日期": as_of.isoformat(),
        "承保有效": chosen is not None,
        "采用保单编号": chosen.get("id") if chosen else None,
        "候选保单数": len(candidates),
        "核验明细": checks,
    }
    if chosen is not None:
        result["承保明细"] = {
            "保单编号": chosen.get("id"),
            "保险公司": chosen.get("保险公司"),
            "保险金额": chosen.get("保险金额"),
            "保险期限": chosen.get("保险期限"),
            "保单状态": chosen.get("status"),
            "关联文物": chosen.get("关联文物"),
        }
    else:
        result["承保明细"] = None
        if not candidates:
            result["原因"] = "未找到该藏品的保单"
        else:
            result["原因"] = "候选保单均不在有效状态或保险期限无效"
    return result


def _arrived(item: dict[str, Any]) -> bool:
    return str(item.get("到场状态") or "") in ARRIVED_STATUSES


def _guide_signback_matches(guide: dict[str, Any] | None) -> bool:
    if not guide:
        return False
    return str(guide.get("status") or "") == "已签回" and str(guide.get("签收结果") or "") == "相符"


def _credential_for_item(item: dict[str, Any]) -> dict[str, Any] | None:
    for row in store.rows(CREDENTIAL_MODULE):
        if int(row.get("展品id") or 0) == int(item.get("id") or 0):
            return row
    return None


def item_detail(item: dict[str, Any]) -> dict[str, Any]:
    """展品台账 + 当前承保 + 已签发回执；改批后仍按快照回放历史。"""
    coverage = evaluate_coverage(item)
    receipts = [row for row in store.rows(RECEIPT_MODULE)
                if int(row.get("展品id") or 0) == int(item.get("id") or 0)]
    guide = find_guide(guide_id=int(item["当前引导单id"])
                       if item.get("当前引导单id") else None)
    if guide is None and item.get("藏品编号"):
        guide = next((row for row in store.rows(GUIDE_MODULE)
                      if row.get("藏品编号") == item.get("藏品编号")
                      and row.get("展览名称") == item.get("展览名称")), None)
    return {
        **deepcopy(item),
        "已到展": _arrived(item),
        "当前承保": coverage,
        "引导单": deepcopy(guide) if guide else None,
        "布展凭据": deepcopy(_credential_for_item(item)),
        "布展回执": [deepcopy(row) for row in receipts],
        "可签发回执": _arrived(item) and coverage["承保有效"],
    }


def guide_detail(guide: dict[str, Any]) -> dict[str, Any]:
    item = find_item(artifact_code=guide.get("藏品编号"), exhibit_name=guide.get("展览名称"))
    coverage = evaluate_coverage(item) if item else None
    receipts = [row for row in store.rows(RECEIPT_MODULE)
                if str(row.get("引导单号")) == str(guide.get("引导单号"))]
    credential = next((row for row in store.rows(CREDENTIAL_MODULE)
                       if str(row.get("引导单号")) == str(guide.get("引导单号"))), None)
    return {
        **deepcopy(guide),
        "展品": deepcopy(item) if item else None,
        "当前承保": coverage,
        "布展凭据": deepcopy(credential) if credential else None,
        "布展回执": [deepcopy(row) for row in receipts],
        "签收相符": _guide_signback_matches(guide),
    }


def receipt_detail(receipt: dict[str, Any]) -> dict[str, Any]:
    """已签发回执的只读视图：原展位、承保明细、核验过程都在快照里。"""
    return deepcopy(receipt)


# ── 写操作（调用方负责事务） ─────────────────────────────────────


def create_item(values: dict[str, Any]) -> dict[str, Any]:
    exhibit_name = str(values.get("展览名称") or "").strip()
    artifact_code = str(values.get("藏品编号") or values.get("关联文物") or "").strip()
    artifact_name = str(values.get("藏品名称") or "").strip()
    if not exhibit_name or not artifact_code:
        raise WorkflowError("缺少展览名称或藏品编号")
    if find_item(artifact_code=artifact_code, exhibit_name=exhibit_name):
        raise WorkflowError(f"展品 {artifact_code} 已在展览「{exhibit_name}」登记")
    item = {
        "id": _next_id(ITEM_MODULE),
        "status": "未到场",
        "pending": True,
        "abnormal": False,
        "展览名称": exhibit_name,
        "藏品编号": artifact_code,
        "藏品名称": artifact_name or artifact_code,
        "展位": str(values.get("展位") or values.get("原展位") or ""),
        "到场状态": "未到场",
        "到场时间": "",
        "签收时间": "",
        "当前引导单id": None,
        "布展时间": "",
        "回执编号": "",
        "备注说明": str(values.get("备注说明") or ""),
    }
    store.rows(ITEM_MODULE).append(item)
    return item


def register_arrival(item: dict[str, Any], values: dict[str, Any] | None = None) -> dict[str, Any]:
    values = values or {}
    arrived_at = str(values.get("到场时间") or item.get("到场时间") or now_text())
    item["到场状态"] = "已到场"
    item["status"] = "已到场"
    item["pending"] = False
    item["到场时间"] = arrived_at
    if values.get("实际布展"):
        item["到场状态"] = "已布展"
        item["status"] = "已布展"
        item["布展时间"] = str(values.get("布展时间") or arrived_at)
    return item


def register_signback(item: dict[str, Any], values: dict[str, Any] | None = None) -> dict[str, Any]:
    values = values or {}
    if str(item.get("到场状态")) not in ARRIVED_STATUSES - {"已布展"}:
        # 签收本身也证明藏品已经到馆；开箱迟报时先补这一点。
        item["到场状态"] = "已到场"
        item["到场时间"] = str(values.get("到场时间") or item.get("到场时间") or now_text())
    item["到场状态"] = "已签收" if item["到场状态"] != "已布展" else "已布展"
    item["status"] = item["到场状态"]
    item["pending"] = False
    item["签收时间"] = str(values.get("签收时间") or now_text())
    if values.get("签收结果") is not None:
        item["签收结果"] = values.get("签收结果")
    return item


def confirm_placement(item: dict[str, Any], values: dict[str, Any] | None = None) -> dict[str, Any]:
    values = values or {}
    if not _arrived(item):
        raise WorkflowError(f"展品 {item.get('藏品编号')} 尚未到场，不能确认布展")
    item["到场状态"] = "已布展"
    item["status"] = "已布展"
    item["pending"] = False
    item["布展时间"] = str(values.get("布展时间") or now_text())
    if values.get("展位"):
        item["展位"] = str(values["展位"])
    return item


def issue_guide(values: dict[str, Any]) -> dict[str, Any]:
    exhibit_name = str(values.get("展览名称") or "").strip()
    artifact_code = str(values.get("藏品编号") or "").strip()
    if not exhibit_name or not artifact_code:
        raise WorkflowError("缺少展览名称或藏品编号")
    item = find_item(artifact_code=artifact_code, exhibit_name=exhibit_name)
    if item is None:
        raise WorkflowError(f"展览「{exhibit_name}」没有登记展品 {artifact_code}")
    group = str(values.get("领单组") or values.get("发放对象") or "外场安装组")
    guide = {
        "id": _next_id(GUIDE_MODULE),
        "status": "已发放",
        "pending": True,
        "abnormal": False,
        "引导单号": str(values.get("引导单号") or _next_code(GUIDE_MODULE, "YD")),
        "展览名称": exhibit_name,
        "藏品编号": artifact_code,
        "藏品名称": item.get("藏品名称"),
        "展位": str(values.get("展位") or item.get("展位") or ""),
        "领单组": group,
        "发放时间": str(values.get("发放时间") or now_text()),
        "领单时间": "",
        "签回时间": "",
        "签收结果": "",
        "展品id": item["id"],
        "备注说明": str(values.get("备注说明") or ""),
    }
    store.rows(GUIDE_MODULE).append(guide)
    item["当前引导单id"] = guide["id"]
    item["status"] = item.get("status") or "未到场"
    return guide


def receive_guide(guide: dict[str, Any], values: dict[str, Any] | None = None) -> dict[str, Any]:
    values = values or {}
    if str(guide.get("status")) in {"已作废"}:
        raise WorkflowError(f"引导单 {guide.get('引导单号')} 已作废")
    if str(guide.get("status")) == "已签回":
        return guide
    guide["status"] = "已领单"
    guide["pending"] = False
    guide["领单时间"] = str(values.get("领单时间") or now_text())
    if values.get("领单组"):
        guide["领单组"] = str(values["领单组"])
    return guide


def signback_guide(guide: dict[str, Any], values: dict[str, Any] | None = None) -> dict[str, Any]:
    """安装组凭旧引导单交回签收；无论承保是否变化都给出可继续的布展凭据。"""
    values = values or {}
    if str(guide.get("status")) == "已作废":
        raise WorkflowError(f"引导单 {guide.get('引导单号')} 已作废，不能签回")
    if str(guide.get("status")) == "已发放":
        # 外场已经实际领单，允许补记领单时间，表示凭旧引导单交回。
        guide["领单时间"] = str(values.get("领单时间") or now_text())
    result = str(values.get("签收结果") or "相符").strip()
    if result not in {"相符", "不符"}:
        raise WorkflowError("签收结果只能是「相符」或「不符」")
    guide["status"] = "已签回"
    guide["pending"] = False
    guide["签回时间"] = str(values.get("签回时间") or now_text())
    guide["签收结果"] = result
    guide["abnormal"] = result != "相符"

    item = find_item(item_id=int(guide.get("展品id")) if guide.get("展品id") else None,
                     artifact_code=guide.get("藏品编号"), exhibit_name=guide.get("展览名称"))
    if item is None:
        raise WorkflowError(f"引导单 {guide.get('引导单号')} 找不到对应展品")
    if result == "相符":
        register_signback(item, values)

    coverage = evaluate_coverage(item)
    credential = _credential_for_item(item)
    if credential is None:
        credential = {
            "id": _next_id(CREDENTIAL_MODULE),
            "status": "待布展",
            "pending": True,
            "abnormal": False,
            "凭据编号": f"PZ-{date.today():%Y}-{len(store.rows(CREDENTIAL_MODULE)) + 1:04d}",
            "引导单号": guide.get("引导单号"),
            "展览名称": guide.get("展览名称"),
            "藏品编号": guide.get("藏品编号"),
            "藏品名称": guide.get("藏品名称"),
            "签收结果": result,
            "发放时间": now_text(),
            "当前保单编号": coverage.get("采用保单编号"),
            "承保有效": coverage.get("承保有效"),
            "可签发回执": bool(coverage.get("承保有效") and result == "相符" and _arrived(item)),
            "备注说明": "凭旧引导单签回后发放，可继续办理布展",
            "展品id": item["id"],
        }
        store.rows(CREDENTIAL_MODULE).append(credential)
    else:
        credential["签收结果"] = result
        credential["当前保单编号"] = coverage.get("采用保单编号")
        credential["承保有效"] = coverage.get("承保有效")
        credential["可签发回执"] = bool(coverage.get("承保有效") and result == "相符" and _arrived(item))
    if result == "相符":
        item["当前引导单id"] = guide["id"]
    return {"guide": guide, "credential": credential, "coverage": coverage, "item": item}


def issue_receipt(values: dict[str, Any]) -> dict[str, Any]:
    """签发单件布展回执：到展 + 签收相符 + 签发时承保有效，三者缺一不可。"""
    item = None
    if values.get("展品id"):
        item = find_item(item_id=int(values["展品id"]))
    if item is None and values.get("藏品编号"):
        item = find_item(artifact_code=str(values["藏品编号"]),
                         exhibit_name=values.get("展览名称"))
    if item is None:
        raise WorkflowError("找不到要签发回执的展品")

    if not _arrived(item):
        raise WorkflowError(f"展品 {item.get('藏品编号')} 尚未到展，不能签发布展回执")

    guide = None
    guide_code = values.get("引导单号") or (find_guide(guide_id=item.get("当前引导单id")) or {}).get("引导单号")
    if guide_code:
        guide = find_guide(guide_code=str(guide_code))
        if guide is None:
            raise WorkflowError(f"引导单 {guide_code} 不存在")
        if guide.get("藏品编号") != item.get("藏品编号"):
            raise WorkflowError(f"引导单 {guide_code} 与展品 {item.get('藏品编号')} 不相符")
    # 已发放引导单的展品必须签回且签收相符；没有引导单、已确认实际布展的展品
    # 才允许仅凭到场状态签发。签回是否相符由引导单自身记录，不能用布展时间绕过。
    if guide is not None and not _guide_signback_matches(guide):
        raise WorkflowError(
            f"引导单 {guide.get('引导单号')} 尚未签回或签收结果不是「相符」，不能签发回执"
        )

    coverage = evaluate_coverage(item)
    if not coverage["承保有效"]:
        raise WorkflowError(
            f"展品 {item.get('藏品编号')} 在签发时没有有效承保：{coverage.get('原因')}"
        )

    existing = next((row for row in store.rows(RECEIPT_MODULE)
                     if int(row.get("展品id") or 0) == int(item["id"])
                     and str(row.get("展览名称")) == str(item.get("展览名称"))
                     and str(row.get("状态")) == "已签发"), None)
    if existing is not None:
        return {"receipt": existing, "coverage": coverage, "item": item, "duplicated": True}

    exhibit_name = str(values.get("展览名称") or item.get("展览名称") or "")
    placement = str(values.get("展位") or item.get("展位") or "")
    issued_at = str(values.get("签发时间") or now_text())
    receipt = {
        "id": _next_id(RECEIPT_MODULE),
        "status": "已签发",
        "pending": False,
        "abnormal": False,
        "回执编号": str(values.get("回执编号") or _next_code(RECEIPT_MODULE, "BZ")),
        "展览名称": exhibit_name,
        "藏品编号": item.get("藏品编号"),
        "藏品名称": item.get("藏品名称"),
        "展品id": item["id"],
        "原展位": placement,
        "展位": placement,
        "引导单号": guide.get("引导单号") if guide else str(values.get("引导单号") or ""),
        "保单编号": coverage["采用保单编号"],
        "保险公司": (coverage["承保明细"] or {}).get("保险公司"),
        "保险金额": (coverage["承保明细"] or {}).get("保险金额"),
        "保险期限": (coverage["承保明细"] or {}).get("保险期限"),
        "承保明细": deepcopy(coverage["承保明细"]),
        "承保核验": deepcopy(coverage),
        "承保有效": True,
        "签发时间": issued_at,
        "签收时间": item.get("签收时间") or "",
        "到场时间": item.get("到场时间") or "",
        "状态": "已签发",
        "immutable": True,
        "备注说明": str(values.get("备注说明") or "按签发时有效承保签发"),
    }
    store.rows(RECEIPT_MODULE).append(receipt)
    item["回执编号"] = receipt["回执编号"]
    item["签发时间"] = issued_at
    item["status"] = "已布展" if item.get("到场状态") == "已布展" else item.get("到场状态", "已签收")
    return {"receipt": receipt, "coverage": coverage, "item": item, "duplicated": False}


def _find_policy(policies: list[dict[str, Any]], policy_id: Any = None,
                 artifact_code: str | None = None) -> dict[str, Any] | None:
    if policy_id not in (None, ""):
        return next((row for row in policies if int(row.get("id", 0)) == int(policy_id)), None)
    if artifact_code:
        candidates = policy_for_item({"藏品编号": artifact_code, "藏品名称": ""}, policies)
        if candidates:
            return candidates[0]
    return None


def apply_endorsement(values: dict[str, Any]) -> dict[str, Any]:
    """保险改批：写新批单 + 更新保单；已签发回执的快照保持不动。

    values 支持：
    - 保单编号 / 藏品编号 / 关联文物 / 新保险金额 / 新保险期限：单件批改；
    - 明细：[{藏品编号, 保单编号, 新保险金额, 新保险期限}]：一张批单覆盖多件；
    - 来源回执：办批单时读取的单件布展回执编号，批单会记下原回执与承保快照；
    - 险期无效：true（或新保险期限写成无效值）时，保单期限被写成「无效」。
    """
    policies = store.rows(POLICY_MODULE)
    receipt_code = str(values.get("来源回执") or values.get("回执编号") or "").strip()
    source_receipt = find_receipt(receipt_code=receipt_code) if receipt_code else None
    if receipt_code and source_receipt is None:
        raise WorkflowError(f"来源回执 {receipt_code} 不存在")

    lines_in = values.get("明细") or values.get("投保明细")
    if isinstance(lines_in, list) and lines_in:
        lines = [dict(line) for line in lines_in]
    else:
        lines = [{}]

    prepared: list[dict[str, Any]] = []
    for line in lines:
        policy_id = line.get("保单编号") or values.get("保单编号")
        artifact_code = str(line.get("藏品编号") or values.get("藏品编号") or "").strip()
        if not artifact_code and not policy_id and source_receipt is not None:
            artifact_code = str(source_receipt.get("藏品编号") or "")
        policy = _find_policy(policies, policy_id, artifact_code)
        if policy is None:
            raise WorkflowError(f"找不到 {artifact_code or policy_id} 对应的保单，无法办理批单")
        if not artifact_code:
            artifact_code = str(policy.get("关联文物") or "")

        new_amount = line.get("新保险金额", values.get("新保险金额"))
        new_period = line.get("新保险期限", values.get("新保险期限"))
        invalidate = bool(line.get("险期无效") or values.get("险期无效"))
        if invalidate:
            new_period = "无效"
        if new_amount is None and new_period is None:
            raise WorkflowError("批单缺少新保险金额或新保险期限")
        effective_period = str(new_period) if new_period is not None else policy.get("保险期限")
        prepared.append({
            "policy": policy,
            "artifact_code": artifact_code,
            "原保险金额": policy.get("保险金额"),
            "新保险金额": policy.get("保险金额") if new_amount is None else float(new_amount),
            "原保险期限": policy.get("保险期限"),
            "新保险期限": effective_period,
            "险期有效": period_is_valid(effective_period),
        })

    group_code = str(values.get("批单号") or _next_code(ENDORSEMENT_MODULE, "PD"))
    detail_lines = [
        {
            "藏品编号": line["artifact_code"],
            "保单编号": line["policy"]["id"],
            "保险公司": line["policy"].get("保险公司"),
            "原保险金额": line["原保险金额"],
            "新保险金额": line["新保险金额"],
            "原保险期限": line["原保险期限"],
            "新保险期限": line["新保险期限"],
            "险期有效": line["险期有效"],
            "来源回执": source_receipt.get("回执编号") if source_receipt else "",
        }
        for line in prepared
    ]

    first = prepared[0]
    baseline = None
    if source_receipt is not None:
        baseline = {
            "回执编号": source_receipt.get("回执编号"),
            "原展位": source_receipt.get("原展位"),
            "保单编号": source_receipt.get("保单编号"),
            "承保明细": deepcopy(source_receipt.get("承保明细")),
            "签发时间": source_receipt.get("签发时间"),
        }
    endorsement = {
        "id": _next_id(ENDORSEMENT_MODULE),
        "status": "已生效",
        "pending": False,
        "abnormal": any(not line["险期有效"] for line in prepared),
        "批单号": group_code,
        "保单编号": first["policy"]["id"],
        "关联文物": "、".join(str(line["artifact_code"]) for line in prepared),
        "保险公司": first["policy"].get("保险公司"),
        "原保险金额": first["原保险金额"],
        "新保险金额": first["新保险金额"],
        "原保险期限": first["原保险期限"],
        "新保险期限": first["新保险期限"],
        "生效时间": str(values.get("生效时间") or now_text()),
        "来源回执编号": source_receipt.get("回执编号") if source_receipt else "",
        "批改前回执承保": baseline,
        "明细": detail_lines,
        "备注说明": str(values.get("备注说明") or "保险改批"),
    }

    for line in prepared:
        policy = line["policy"]
        policy["保险金额"] = line["新保险金额"]
        policy["保险期限"] = line["新保险期限"]
        policy["status"] = "保障中" if line["险期有效"] else "已到期"
        policy["pending"] = False
        policy["abnormal"] = not line["险期有效"]
        policy["最后批单号"] = group_code
        policy["批单时间"] = endorsement["生效时间"]

    store.rows(ENDORSEMENT_MODULE).append(endorsement)
    return endorsement


def invalidate_period(values: dict[str, Any]) -> dict[str, Any]:
    """把某件藏品的险期设为无效；已有回执的快照不受影响。"""
    return apply_endorsement({**values, "险期无效": True})


# ── 只读聚合 ────────────────────────────────────────────────────


def roster(exhibit_name: str | None = None) -> dict[str, Any]:
    """布展名单：只看已签发回执，签发后的改批不能追溯删除。"""
    receipts = [row for row in store.rows(RECEIPT_MODULE)
                if str(row.get("状态")) == "已签发" and bool(row.get("承保有效"))]
    if exhibit_name:
        receipts = [row for row in receipts
                    if exhibit_name in str(row.get("展览名称", ""))]
    items = []
    for receipt in receipts:
        item = find_item(item_id=int(receipt.get("展品id") or 0)) or find_item(
            artifact_code=receipt.get("藏品编号"), exhibit_name=receipt.get("展览名称"))
        if item is None or not _arrived(item):
            continue
        items.append({
            "回执编号": receipt.get("回执编号"),
            "展品id": item.get("id"),
            "藏品编号": receipt.get("藏品编号"),
            "藏品名称": receipt.get("藏品名称"),
            "展览名称": receipt.get("展览名称"),
            "原展位": receipt.get("原展位"),
            "保单编号": receipt.get("保单编号"),
            "承保明细": deepcopy(receipt.get("承保明细")),
            "签发时间": receipt.get("签发时间"),
            "到场状态": item.get("到场状态"),
        })
    return {"展览名称": exhibit_name, "count": len(items), "items": items}


def coverage_audit(artifact_code: str | None = None,
                   exhibit_name: str | None = None) -> dict[str, Any]:
    """把回执签发时的承保与之后批单的结果并排核对。

    每个已签发回执都会找出引用它的批单，并逐项确认：
    - 回执快照里的原展位、保单编号、承保明细没有被之后的改批改写；
    - 批单记录的「批改前回执承保」与回执快照一致；
    - 批单各条明细在办理时是否形成有效险期。
    """
    items = store.rows(ITEM_MODULE)
    if artifact_code:
        items = [row for row in items
                 if artifact_code in f"{row.get('藏品编号', '')} {row.get('藏品名称', '')}"]
    if exhibit_name:
        items = [row for row in items if exhibit_name in str(row.get("展览名称", ""))]

    endorsements_all = store.rows(ENDORSEMENT_MODULE)
    result = []
    for item in items:
        receipts = [row for row in store.rows(RECEIPT_MODULE)
                    if int(row.get("展品id") or 0) == int(item.get("id") or 0)]
        endorsements = [row for row in endorsements_all
                        if any(line.get("藏品编号") == item.get("藏品编号")
                               for line in row.get("明细", [])
                               if isinstance(line, dict))
                        or _artifact_matches(row.get("关联文物"), item)]
        correlations = []
        for receipt in receipts:
            related = [e for e in endorsements
                       if str(e.get("来源回执编号") or "") == str(receipt.get("回执编号") or "")]
            for endorsement in related:
                baseline = endorsement.get("批改前回执承保") or {}
                lines = [line for line in endorsement.get("明细", [])
                         if line.get("藏品编号") == receipt.get("藏品编号")]
                correlations.append({
                    "回执编号": receipt.get("回执编号"),
                    "批单号": endorsement.get("批单号"),
                    "签发时保单编号": receipt.get("保单编号"),
                    "批改前保单编号": baseline.get("保单编号"),
                    "签发时承保明细": deepcopy(receipt.get("承保明细")),
                    "批改前回执承保": deepcopy(baseline),
                    "快照一致": bool(
                        baseline.get("保单编号") == receipt.get("保单编号")
                        and baseline.get("原展位") == receipt.get("原展位")
                        and baseline.get("承保明细") == receipt.get("承保明细")
                    ),
                    "批改明细": deepcopy(lines),
                    "改批时险期有效": all(line.get("险期有效") for line in lines) if lines else None,
                })
        result.append({
            "展品id": item.get("id"),
            "藏品编号": item.get("藏品编号"),
            "藏品名称": item.get("藏品名称"),
            "展览名称": item.get("展览名称"),
            "已到展": _arrived(item),
            "当前承保": evaluate_coverage(item),
            "已签发回执": [receipt_detail(row) for row in receipts],
            "保险改批": [deepcopy(row) for row in endorsements],
            "回执批单核对": correlations,
            "历史回执仍可调阅": all(bool(row.get("immutable")) for row in receipts) if receipts else None,
        })
    return {"count": len(result), "items": result}


def exhibition_summary(exhibit_name: str | None = None) -> dict[str, Any]:
    items = store.rows(ITEM_MODULE)
    if exhibit_name:
        items = [row for row in items if exhibit_name in str(row.get("展览名称", ""))]
    return {
        "展览名称": exhibit_name,
        "展品数": len(items),
        "已到展": sum(1 for row in items if _arrived(row)),
        "已签发回执": sum(1 for row in items
                         if any(r.get("展品id") == row.get("id") and r.get("状态") == "已签发"
                                for r in store.rows(RECEIPT_MODULE))),
        "可签发回执": sum(1 for row in items
                          if _arrived(row) and evaluate_coverage(row)["承保有效"]),
    }


def submit_endorsement_with_signback(values: dict[str, Any]) -> dict[str, Any]:
    """保险改批与安装组签回同一次提交：一个事务里两件事同时生效。

    ``values`` 里既包含批单字段（见 apply_endorsement），又包含
    ``引导单号``/``引导单id``、``签收结果``。任何一侧校验失败，
    这次提交整体回滚，不会出现「批单已生效但签回没落库」的半截状态。
    """
    guide_ref = values.get("引导单号") or values.get("引导单id")
    if not guide_ref:
        raise WorkflowError("同时提交签回时必须给出引导单号或引导单id")
    guide = find_guide(guide_id=int(guide_ref)) if str(guide_ref).isdigit() else None
    if guide is None:
        guide = find_guide(guide_code=str(guide_ref))
    if guide is None:
        raise WorkflowError(f"引导单 {guide_ref} 不存在")

    endorsement = apply_endorsement(values)
    signback = signback_guide(guide, values)
    return {
        "endorsement": endorsement,
        "guide": signback["guide"],
        "credential": signback["credential"],
        "coverage": signback["coverage"],
        "item": signback["item"],
        "atomic": True,
    }
