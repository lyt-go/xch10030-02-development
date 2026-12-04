"""高湿巡查派工接口：告警区域图、签出派工单、交接、复查结果与虫霉防治资格。

固定路径必须在 /api/{module} 之前注册，避免被通用资源路由抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.services import patrol
from app.store import store

router = APIRouter(prefix="/api/patrol", tags=["高湿巡查派工"])


def _require(value: Any, message: str) -> Any:
    if value is None:
        raise HTTPException(status_code=400, detail=message)
    return value


@router.get("/alerts")
def list_alerts() -> dict[str, Any]:
    rows = list(store.rows("humidity_alert"))
    return {"items": rows, "total": len(rows)}


@router.get("/alerts/{alert_id}/zone-map")
def alert_zone_map(alert_id: int) -> dict[str, Any]:
    result, message = patrol.alert_zone_map(alert_id)
    _require(result, message)
    return result


@router.get("/dispatches")
def list_dispatches(round_key: str | None = Query(default=None, alias="round")) -> dict[str, Any]:
    rows = patrol.list_dispatches(round_key)
    return {"items": rows, "total": len(rows)}


@router.post("/dispatches")
def issue_dispatch(values: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    result, message = patrol.issue_dispatch(values)
    _require(result, message)
    return result


@router.get("/dispatches/{dispatch_id}")
def dispatch_detail(dispatch_id: int) -> dict[str, Any]:
    result, message = patrol.dispatch_detail(dispatch_id)
    _require(result, message)
    return result


@router.get("/dispatches/{dispatch_id}/execution-check")
def execution_check(dispatch_id: int, person: str = Query(default="")) -> dict[str, Any]:
    result, message = patrol.execution_check(dispatch_id, person)
    _require(result, message)
    return result


@router.post("/receipts/{receipt_id}/supplement")
def supplement_receipt(
    receipt_id: int, values: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    result, message = patrol.supplement_receipt(receipt_id, str(values.get("补传人") or ""))
    _require(result, message)
    return result


@router.post("/dispatches/{dispatch_id}/requests/resume")
def request_resume(
    dispatch_id: int, values: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    result, message = patrol.request_resume(dispatch_id, str(values.get("申请人") or ""))
    _require(result, message)
    return result


@router.post("/dispatches/{dispatch_id}/requests/takeover")
def request_takeover(
    dispatch_id: int, values: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    result, message = patrol.request_takeover(
        dispatch_id, str(values.get("申请人") or ""), str(values.get("展厅") or "B厅"),
    )
    _require(result, message)
    return result


@router.get("/conflicts")
def list_conflicts(dispatch_id: int | None = Query(default=None)) -> dict[str, Any]:
    result, message = patrol.list_conflicts(dispatch_id)
    _require(result, message)
    return result


@router.post("/dispatches/{dispatch_id}/resolve")
def resolve_conflict(
    dispatch_id: int, values: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    result, message = patrol.resolve_conflict(dispatch_id, str(values.get("裁决") or "按厅分工"))
    _require(result, message)
    return result


@router.post("/results")
def create_result(values: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    result, message, merged = patrol.create_result(values)
    _require(result, message)
    return {"entry": result, "message": message, "merged": merged, "ok": True}


@router.post("/results/{result_id}/submit")
def submit_result(
    result_id: int, values: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    result, message = patrol.submit_result(result_id, str(values.get("提交人") or ""))
    _require(result, message)
    return {"entry": result, "message": "复查结果已提交", "ok": True}


@router.get("/pest-workbench")
def pest_workbench(round_key: str | None = Query(default=None, alias="round")) -> dict[str, Any]:
    result, message = patrol.pest_workbench(round_key)
    _require(result, message)
    return result


@router.post("/pest-claims")
def claim_round(values: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    result, message = patrol.claim_round(values)
    _require(result, message)
    return {"entry": result, "message": "本轮执行资格已领取", "ok": True}


@router.get("/audit")
def audit_trail(
    dispatch_id: int | None = Query(default=None),
    round_key: str | None = Query(default=None, alias="round"),
) -> dict[str, Any]:
    return patrol.audit_trail(dispatch_id, round_key)
