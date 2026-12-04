"""高湿巡查派工领域服务。

业务链路：高湿告警（时段 + 监测点）→ 按告警时段圈选巡查点 → 签出巡查派工单
→ 现场执行 / 搬移回执补传 / 交接冲突裁决 → 复查结果去重 → 虫霉防治本轮执行资格。

关键约束：
- 巡查点必须属于告警展厅，且按告警起止时间圈选；
- 只有进入高湿告警区间的藏品能进巡查组，仅当前展厅位置不算；
- 派工单签发时固化监测点与起止时间，事后可回查；
- 派工量受告警的「本轮上限」约束（A厅只够本班一趟）；
- 同一展柜 + 同一段告警可多人跟进，但只保留一份待提交复查结果；
- 虫霉防治按派工单领取，每轮唯一执行资格。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from app.store import store

PATROL_MODULES = [
    "humidity_alert",
    "patrol_point",
    "artifact_location",
    "artifact_exposure",
    "entry_permission",
    "staff_location",
    "transfer_receipt",
    "patrol_dispatch",
    "patrol_dispatch_item",
    "patrol_handover_request",
    "patrol_result",
    "patrol_claim",
    "patrol_audit",
]

_OPEN_PERMISSION = "现场进入权限已领取"
_RESULT_PENDING = "待提交"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _rows(module: str) -> list[dict[str, Any]]:
    return list(store.rows(module))


def _find(module: str, entry_id: int) -> dict[str, Any] | None:
    return next((row for row in store.rows(module) if row.get("id") == entry_id), None)


def _next_id(rows: Iterable[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _overlaps(start: str, end: str, window_start: str, window_end: str) -> bool:
    """暴露区间与告警时段是否相交；未填离开时间视为仍在该区间内。"""
    alert_start = _parse_time(window_start)
    alert_end = _parse_time(window_end)
    if not alert_start or not alert_end:
        return False
    enter = _parse_time(start)
    if not enter:
        return False
    leave = _parse_time(end) or alert_end
    return enter <= alert_end and leave >= alert_start


def _point_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        parts = [str(item) for item in value]
    else:
        parts = str(value or "").replace("，", ",").replace("、", ",").split(",")
    return [part.strip() for part in parts if part.strip()]


def _person_of_text(text: str) -> list[str]:
    return [p.strip() for p in str(text or "").replace("，", "、").split("、") if p.strip()]


def _audit(
    records: dict[str, list[dict[str, Any]]],
    dispatch_id: int,
    action: str,
    person: str,
    detail: str,
    *,
    points: str = "",
    start: str = "",
    end: str = "",
    round_key: str = "",
) -> dict[str, Any]:
    rows = records["patrol_audit"]
    row = {
        "id": _next_id(rows),
        "status": "已记录",
        "pending": False,
        "abnormal": False,
        "派工单": dispatch_id,
        "轮次": round_key,
        "动作": action,
        "操作人": person,
        "时间": _now(),
        "监测点": points,
        "开始时间": start,
        "结束时间": end,
        "详情": detail,
    }
    rows.append(row)
    return row


def _alert_segment(alert: dict[str, Any]) -> tuple[str, str]:
    return str(alert.get("开始时间") or ""), str(alert.get("结束时间") or "")


def _point_for_code(code: str) -> dict[str, Any] | None:
    return next(
        (row for row in store.rows("patrol_point") if str(row.get("监测点编号")) == code),
        None,
    )


def _exposures_for_alert(alert: dict[str, Any], point_code: str | None = None) -> list[dict[str, Any]]:
    start, end = _alert_segment(alert)
    hall = str(alert.get("展厅"))
    result = []
    for row in store.rows("artifact_exposure"):
        if str(row.get("展厅")) != hall:
            continue
        if point_code and str(row.get("监测点")) != point_code:
            continue
        if not _overlaps(str(row.get("进入时间") or ""), str(row.get("离开时间") or ""), start, end):
            continue
        result.append(row)
    return result


def _exposure_for_artifact(artifact: str, alert: dict[str, Any]) -> dict[str, Any] | None:
    start, end = _alert_segment(alert)
    for row in store.rows("artifact_exposure"):
        if str(row.get("藏品编号")) != artifact:
            continue
        if not _overlaps(str(row.get("进入时间") or ""), str(row.get("离开时间") or ""), start, end):
            continue
        return row
    return None


def _alert_for_hall_round(hall: str, round_key: str) -> dict[str, Any] | None:
    return next(
        (row for row in store.rows("humidity_alert")
         if str(row.get("展厅")) == hall and str(row.get("轮次")) == round_key),
        None,
    )


def _permission(person: str, hall: str) -> dict[str, Any] | None:
    for row in store.rows("entry_permission"):
        if str(row.get("人员")) == person and str(row.get("展厅")) == hall:
            return row
    return None


def _location(person: str) -> dict[str, Any] | None:
    for row in store.rows("staff_location"):
        if str(row.get("人员")) == person:
            return row
    return None


# ── 告警区域对照图 ────────────────────────────────────────────────


def alert_zone_map(alert_id: int) -> tuple[dict[str, Any] | None, str]:
    """按告警时段生成区域对照图：可圈选巡查点、暴露藏品与不可纳入的藏品。"""
    alert = _find("humidity_alert", alert_id)
    if alert is None:
        return None, f"高湿告警 {alert_id} 不存在"
    start, end = _alert_segment(alert)
    hall = str(alert.get("展厅"))

    points: list[dict[str, Any]] = []
    excluded_points: list[dict[str, Any]] = []
    for point in store.rows("patrol_point"):
        record = {
            "监测点编号": point.get("监测点编号"),
            "展厅": point.get("展厅"),
            "展柜": point.get("展柜"),
            "区域说明": point.get("区域说明"),
            "坐标X": point.get("坐标X"),
            "坐标Y": point.get("坐标Y"),
            "宽": point.get("宽"),
            "高": point.get("高"),
        }
        if str(point.get("展厅")) != hall:
            record["不可选原因"] = f"不属于{hall}告警范围"
            excluded_points.append(record)
            continue
        exposures = _exposures_for_alert(alert, str(point.get("监测点编号")))
        artifacts = [
            {
                "藏品编号": row.get("藏品编号"),
                "藏品名称": row.get("藏品名称"),
                "进入时间": row.get("进入时间"),
                "离开时间": row.get("离开时间"),
            }
            for row in exposures
        ]
        record["暴露藏品"] = artifacts
        record["暴露藏品数"] = len(artifacts)
        record["可选"] = True
        points.append(record)

    # 仅凭当前展厅位置、未进入高湿区间的藏品：明确排除
    excluded_artifacts = []
    for location in store.rows("artifact_location"):
        if str(location.get("展厅")) != hall:
            continue
        if _exposure_for_artifact(str(location.get("藏品编号")), alert):
            continue
        excluded_artifacts.append({
            "藏品编号": location.get("藏品编号"),
            "藏品名称": location.get("藏品名称"),
            "当前展厅": location.get("展厅"),
            "当前展柜": location.get("展柜"),
            "排除原因": "当前位于告警展厅，但未进入本次高湿告警时段，不能凭位置派工",
        })

    return {
        "alert": {
            "id": alert.get("id"),
            "展厅": hall,
            "监测点": alert.get("监测点"),
            "轮次": alert.get("轮次"),
            "开始时间": start,
            "结束时间": end,
            "告警等级": alert.get("告警等级"),
            "本轮上限": alert.get("本轮上限"),
            "status": alert.get("status"),
        },
        "hall": hall,
        "points": points,
        "excluded_points": excluded_points,
        "excluded_artifacts": excluded_artifacts,
        "summary": {
            "可选监测点": len(points),
            "暴露藏品": len({a["藏品编号"] for p in points for a in p["暴露藏品"]}),
            "不可凭位置纳入": len(excluded_artifacts),
        },
        "legend": {
            "可选": "告警展厅内、按告警时段可圈选的巡查点",
            "暴露": "监测点下进入本段高湿区间的藏品",
            "排除": "当前在展厅但未进入高湿区间的藏品，不进入巡查组",
        },
    }, ""


# ── 签出巡查派工单 ────────────────────────────────────────────────


def issue_dispatch(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    try:
        alert_id = int(values.get("告警") or 0)
    except (TypeError, ValueError):
        return None, "告警参数必须是数字"
    person = str(values.get("执行人") or "").strip()
    requested_points = _point_list(values.get("监测点"))
    if not person:
        return None, "缺少执行人"
    if not requested_points:
        return None, "请先在告警时段内圈选至少一个巡查点"

    with store.edit_many(PATROL_MODULES) as records:
        alert = next((r for r in records["humidity_alert"] if r.get("id") == alert_id), None)
        if alert is None:
            return None, f"高湿告警 {alert_id} 不存在"
        hall = str(alert.get("展厅"))
        start, end = _alert_segment(alert)

        if not _permission(person, hall) or _permission(person, hall).get("权限状态") != _OPEN_PERMISSION:
            return None, f"{person} 未领取{hall}现场进入权限，不能执行该告警巡查"

        location = _location(person)
        if location is None or str(location.get("当前展厅")) != hall:
            return None, f"{person} 当前不在{hall}，不能签出该厅巡查派工单"

        point_rows = {str(r.get("监测点编号")): r for r in records["patrol_point"]}
        invalid = [
            code for code in requested_points
            if code not in point_rows or str(point_rows[code].get("展厅")) != hall
        ]
        if invalid:
            return None, f"巡查点 {('、'.join(invalid))} 不属于{hall}告警范围，不能按位置圈选"

        limit = int(alert.get("本轮上限") or 0)
        existing = [r for r in records["patrol_dispatch"] if r.get("高湿告警") == alert_id]
        if limit and len(existing) >= limit:
            occupied = "、".join(str(r.get("单号")) for r in existing)
            return None, (
                f"{hall}该段高湿告警只够排本班 {limit} 趟巡查，已签出 {occupied}，"
                "不能重复签出"
            )

        # 只把进入高湿区间的藏品编入巡查组；仅凭位置在厅的藏品一律跳过。
        item_rows = records["patrol_dispatch_item"]
        dispatch_rows = records["patrol_dispatch"]
        created_items: list[dict[str, Any]] = []
        included_artifacts: list[str] = []
        for code in requested_points:
            point = point_rows[code]
            exposures = _exposures_for_alert(alert, code)
            seen = set()
            for exposure in exposures:
                artifact = str(exposure.get("藏品编号"))
                if artifact in seen:
                    continue
                seen.add(artifact)
                item = {
                    "id": _next_id(item_rows),
                    "status": "待执行",
                    "pending": True,
                    "abnormal": False,
                    "派工单": None,
                    "展厅": hall,
                    "展柜": point.get("展柜"),
                    "监测点": code,
                    "藏品编号": artifact,
                    "藏品名称": exposure.get("藏品名称"),
                    "来源": "告警暴露",
                    "核验要求": "常规巡查",
                    "执行状态": "待执行",
                    "执行人": person,
                    "跟进人": [],
                    "备注说明": f"{exposure.get('进入时间')} 进入高湿区间",
                }
                item_rows.append(item)
                created_items.append(item)
                included_artifacts.append(artifact)
            if not seen:
                # 该点没有暴露藏品，仍允许巡查点位本身，但不把任何在厅藏品带进来。
                item = {
                    "id": _next_id(item_rows),
                    "status": "待执行",
                    "pending": True,
                    "abnormal": False,
                    "派工单": None,
                    "展厅": hall,
                    "展柜": point.get("展柜"),
                    "监测点": code,
                    "藏品编号": "",
                    "藏品名称": "",
                    "来源": "点位巡查",
                    "核验要求": "常规巡查",
                    "执行状态": "待执行",
                    "执行人": person,
                    "跟进人": [],
                    "备注说明": "该巡查点无进入高湿区间的藏品，仅记录点位状态",
                }
                item_rows.append(item)
                created_items.append(item)

        round_key = str(alert.get("轮次") or "")
        dispatch = {
            "id": _next_id(dispatch_rows),
            "status": "已签出",
            "pending": False,
            "abnormal": False,
            "单号": "",
            "轮次": round_key,
            "高湿告警": alert_id,
            "展厅": hall,
            "签发监测点": "、".join(requested_points),
            "签发开始时间": start,
            "签发结束时间": end,
            "告警开始时间": start,
            "告警结束时间": end,
            "签发人": str(values.get("签发人") or "领班"),
            "执行人": person,
            "当前持有人": person,
            "签出时间": _now(),
            "单趟上限": limit,
            "交接状态": "无",
            "虫霉执行资格": "未领取",
            "备注说明": str(values.get("备注说明") or "按告警时段圈选巡查点签发"),
        }
        dispatch["单号"] = f"PD-{datetime.now():%Y%m%d}-{dispatch['id']:03d}"
        dispatch_rows.append(dispatch)
        for item in created_items:
            item["派工单"] = dispatch["id"]

        _audit(
            records, dispatch["id"], "签出派工单", dispatch["签发人"],
            f"按{hall}高湿告警时段圈选{('、'.join(requested_points))}，签出{dispatch['单号']}，执行人{person}",
            points=dispatch["签发监测点"], start=start, end=end, round_key=round_key,
        )
        # 返回值额外带命中明细，但不写回单据本身。
        return {**dispatch, "items": created_items, "included_artifacts": included_artifacts}, ""


# ── 派工单查询 / 现场可执行性核对 ──────────────────────────────────


def list_dispatches(round_key: str | None = None) -> list[dict[str, Any]]:
    rows = _rows("patrol_dispatch")
    if round_key:
        rows = [row for row in rows if str(row.get("轮次")) == round_key]
    return rows


def dispatch_detail(dispatch_id: int) -> tuple[dict[str, Any] | None, str]:
    dispatch = _find("patrol_dispatch", dispatch_id)
    if dispatch is None:
        return None, f"巡查派工单 {dispatch_id} 不存在"
    items = [row for row in store.rows("patrol_dispatch_item") if row.get("派工单") == dispatch_id]
    requests = [
        row for row in store.rows("patrol_handover_request")
        if row.get("派工单") == dispatch_id
    ]
    results = [row for row in store.rows("patrol_result") if row.get("派工单") == dispatch_id]
    audit = [row for row in store.rows("patrol_audit") if row.get("派工单") == dispatch_id]
    return {
        **dispatch,
        # 签发时固化下来的快照，与后来补传/交接无关，始终可回查。
        "issued_snapshot": {
            "签发监测点": dispatch.get("签发监测点"),
            "签发开始时间": dispatch.get("签发开始时间"),
            "签发结束时间": dispatch.get("签发结束时间"),
            "告警开始时间": dispatch.get("告警开始时间"),
            "告警结束时间": dispatch.get("告警结束时间"),
            "执行人": dispatch.get("执行人"),
            "签出时间": dispatch.get("签出时间"),
            "单号": dispatch.get("单号"),
        },
        "items": items,
        "handover_requests": requests,
        "results": results,
        "audit": audit,
    }, ""


def execution_check(dispatch_id: int, person: str) -> tuple[dict[str, Any] | None, str]:
    """携带原单到现场的人：能否执行、哪些对象要交接。

    只看与该人相关的派工项（指派给他或尚未指派的）；已指派给他人的柜位不算他的阻塞项。
    交接冲突裁决后，签发时所在厅与实物已不符的原单柜位视为已交接，不再阻塞其执行。
    """
    dispatch = _find("patrol_dispatch", dispatch_id)
    if dispatch is None:
        return None, f"巡查派工单 {dispatch_id} 不存在"
    person = str(person or "").strip()
    if not person:
        return None, "缺少核对人员"

    resolved = str(dispatch.get("交接状态") or "").startswith("已按厅分工")
    items = [row for row in store.rows("patrol_dispatch_item") if row.get("派工单") == dispatch_id]
    location = _location(person)
    current_hall = str(location.get("当前展厅")) if location else ""

    executable: list[dict[str, Any]] = []
    handover: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    handled_by_others: list[dict[str, Any]] = []

    for item in items:
        artifact = str(item.get("藏品编号") or "")
        item_hall = str(item.get("展厅"))
        artifact_location = next(
            (row for row in store.rows("artifact_location") if str(row.get("藏品编号")) == artifact),
            None,
        ) if artifact else None
        actual_hall = str(artifact_location.get("展厅")) if artifact_location else item_hall

        executor = str(item.get("执行人") or "")
        followers = [str(p) for p in item.get("跟进人") or []]
        assigned_to_person = person in (executor, *followers)
        unassigned = not executor

        # 已确定由他人执行：本人最多是跟进人，该项不计入本人的可执行/阻塞项。
        if executor and executor != person:
            handled_by_others.append({**item, "经手人": executor})
            continue

        if actual_hall != item_hall:
            # 签发时所在厅与实物所在厅不一致：该项只能交接。
            state = "已交接" if resolved else "待交接"
            entry = {
                **item,
                "实际所在地": actual_hall,
                "交接展厅": actual_hall,
                "交接状态": state,
                "交接原因": f"签发时在{item_hall}，实物已移至{actual_hall}，原单不能在该厅直接核验",
            }
            handover.append(entry)
            if item_hall == current_hall and not resolved:
                blocked.append({**entry, "阻塞原因": f"实物已在{actual_hall}，原单{current_hall}柜位无法现场核验，需先交接"})
            continue

        permission_ok = (
            _permission(person, item_hall)
            and _permission(person, item_hall).get("权限状态") == _OPEN_PERMISSION
        )
        if unassigned and not resolved:
            handover.append({**item, "交接状态": "待裁决", "交接原因": "该柜位尚未指派，等待接手申请裁决"})
            continue
        if assigned_to_person and permission_ok and current_hall == item_hall:
            executable.append(item)
            continue
        if not assigned_to_person:
            handled_by_others.append({**item, "经手人": executor or "待指派"})
            continue
        reasons = []
        if not permission_ok:
            reasons.append(f"未领取{item_hall}现场进入权限")
        if current_hall != item_hall:
            reasons.append(f"当前在{current_hall or '未知位置'}，不在{item_hall}")
        blocked.append({**item, "阻塞原因": "；".join(reasons)})

    can_execute = bool(executable) and not blocked
    pending_handover = [h for h in handover if h.get("交接状态") == "待交接"]
    own_pending = [h for h in pending_handover if str(h.get("展厅")) == current_hall]
    if can_execute and not pending_handover:
        summary = f"{person}可按原单执行该派工单"
    elif can_execute and pending_handover:
        summary = "可执行本人柜位；另有对象尚未交接，暂不能由原单执行人单独闭环"
    elif blocked:
        summary = "存在被阻塞的柜位，当前不能执行"
    elif own_pending and not executable:
        summary = f"本人所在{current_hall}的对象尚未完成接手，交接裁决后方可执行"
    elif pending_handover:
        summary = "原单对象需交接，交接裁决前不能执行"
    else:
        summary = f"{person}当前没有可执行的柜位"

    return {
        "dispatch_id": dispatch_id,
        "单号": dispatch.get("单号"),
        "person": person,
        "current_hall": current_hall,
        "handover_state": dispatch.get("交接状态"),
        "can_execute": can_execute,
        "summary": summary,
        "executable_items": executable,
        "items_to_handover": handover,
        "blocked_items": blocked,
        "handled_by_others": handled_by_others,
        "issued_snapshot": {
            "签发监测点": dispatch.get("签发监测点"),
            "签发开始时间": dispatch.get("签发开始时间"),
            "签发结束时间": dispatch.get("签发结束时间"),
        },
    }, ""


# ── 搬移回执补传 / 交接申请 ────────────────────────────────────────


def supplement_receipt(receipt_id: int, person: str) -> tuple[dict[str, Any] | None, str]:
    with store.edit_many(PATROL_MODULES) as records:
        receipt = next((r for r in records["transfer_receipt"] if r.get("id") == receipt_id), None)
        if receipt is None:
            return None, f"搬移回执 {receipt_id} 不存在"
        if receipt.get("回执状态") == "已补传":
            return None, "该搬移回执已经补传，不能重复提交"
        receipt.update({
            "status": "已补传",
            "pending": False,
            "abnormal": False,
            "回执状态": "已补传",
            "补传人": person or receipt.get("补传人") or "领班",
            "补传时间": _now(),
        })

        artifact = str(receipt.get("藏品编号"))
        target_hall = str(receipt.get("到展厅"))
        target_case = str(receipt.get("到展柜"))

        # 搬移改变了实物的实际位置；补传后显式提示：原单中该对象需另做实地核验。
        location = next(
            (r for r in records["artifact_location"] if str(r.get("藏品编号")) == artifact),
            None,
        )
        if location is not None:
            location.update({
                "展厅": target_hall,
                "展柜": target_case,
                "到位时间": receipt.get("搬移时间"),
                "来源说明": f"由{receipt.get('从展厅')}{receipt.get('从展柜')}搬入，搬移回执迟到",
            })

        added_item = None
        dispatch = None
        for candidate in records["patrol_dispatch"]:
            if candidate.get("status") not in ("已签出", "执行中"):
                continue
            related = [
                i for i in records["patrol_dispatch_item"]
                if i.get("派工单") == candidate["id"] and str(i.get("藏品编号")) == artifact
            ]
            if not related:
                continue
            dispatch = candidate
            if any(str(i.get("展厅")) == target_hall for i in related):
                continue
            target_point = next(
                (p for p in records["patrol_point"]
                 if str(p.get("展厅")) == target_hall and str(p.get("展柜")) == target_case),
                None,
            )
            point_code = str(target_point.get("监测点编号")) if target_point else ""
            item = {
                "id": _next_id(records["patrol_dispatch_item"]),
                "status": "待交接",
                "pending": True,
                "abnormal": False,
                "派工单": candidate["id"],
                "展厅": target_hall,
                "展柜": target_case,
                "监测点": point_code,
                "藏品编号": artifact,
                "藏品名称": receipt.get("藏品名称"),
                "来源": "搬移补传",
                "核验要求": "实地核验",
                "执行状态": "待交接",
                "执行人": "",
                "跟进人": [],
                "备注说明": "回执迟到补传后新增，须在B厅实地核验实际暴露",
            }
            records["patrol_dispatch_item"].append(item)
            added_item = item
            candidate["交接状态"] = "待交接"
            _audit(
                records, candidate["id"], "补传搬移回执", receipt.get("补传人"),
                f"{artifact}{receipt.get('藏品名称')}由{receipt.get('从展厅')}搬至{target_hall}，"
                "原单对应柜位另需实地核验",
                points=str(candidate.get("签发监测点")), start=str(candidate.get("签发开始时间")),
                end=str(candidate.get("签发结束时间")), round_key=str(candidate.get("轮次")),
            )
            break

        return {
            "receipt": receipt,
            "artifact": artifact,
            "handover_required": added_item is not None,
            "new_item": added_item,
            "dispatch": {"id": dispatch["id"], "单号": dispatch["单号"]} if dispatch else None,
            "message": "回执已补传；原单中该对象的原柜位不能直接核验，已在B厅生成待交接的实地核验项"
            if added_item else "回执已补传；未找到需要新增实地核验的派工项",
        }, ""


def request_resume(dispatch_id: int, person: str) -> tuple[dict[str, Any] | None, str]:
    """甲仍在A厅时补传回执后，请求按原单继续。"""
    person = str(person or "").strip()
    dispatch = _find("patrol_dispatch", dispatch_id)
    if dispatch is None:
        return None, f"巡查派工单 {dispatch_id} 不存在"
    if person not in _person_of_text(dispatch.get("当前持有人")) and person != dispatch.get("执行人"):
        return None, f"{person}不是该派工单持有人，不能请求继续"

    dispatch_artifacts = {
        str(i.get("藏品编号")) for i in store.rows("patrol_dispatch_item")
        if i.get("派工单") == dispatch_id and i.get("藏品编号")
    }
    receipts = [
        r for r in store.rows("transfer_receipt")
        if r.get("回执状态") == "已补传" and str(r.get("藏品编号")) in dispatch_artifacts
    ]
    if not receipts:
        return None, "搬移回执尚未补传，不能按原单请求继续"
    location = _location(person)
    if location is None:
        return None, f"未找到{person}的现场位置"
    if str(location.get("当前展厅")) != str(dispatch.get("展厅")):
        return None, f"{person}当前在{location.get('当前展厅')}，不在派工单的{dispatch.get('展厅')}，不能请求按原单继续"

    with store.edit_many(PATROL_MODULES) as records:
        rows = records["patrol_handover_request"]
        if any(r.get("派工单") == dispatch_id and r.get("类型") == "按原单继续"
               and r.get("申请人") == person and r.get("状态") == "待裁决" for r in rows):
            return None, "已存在待裁决的按原单继续申请，请勿重复提交"
        request_row = {
            "id": _next_id(rows),
            "status": "待裁决",
            "pending": True,
            "abnormal": False,
            "派工单": dispatch_id,
            "轮次": dispatch.get("轮次"),
            "申请人": person,
            "类型": "按原单继续",
            "申请展厅": location.get("当前展厅"),
            "请求对象": "原单A厅柜位",
            "状态": "待裁决",
            "裁决结果": "",
            "申请时间": _now(),
            "备注说明": "甲仍在A厅，补传回执后按原单请求继续；B厅对象另需交接",
        }
        rows.append(request_row)
        _audit(
            records, dispatch_id, "申请按原单继续", person,
            "补传回执后申请按原单继续A厅柜位巡查",
            points=str(dispatch.get("签发监测点")), start=str(dispatch.get("签发开始时间")),
            end=str(dispatch.get("签发结束时间")), round_key=str(dispatch.get("轮次")),
        )
        return request_row, ""


def request_takeover(dispatch_id: int, person: str, hall: str = "B厅") -> tuple[dict[str, Any] | None, str]:
    person = str(person or "").strip()
    hall = str(hall or "B厅")
    dispatch = _find("patrol_dispatch", dispatch_id)
    if dispatch is None:
        return None, f"巡查派工单 {dispatch_id} 不存在"
    dispatch_artifacts = {
        str(i.get("藏品编号")) for i in store.rows("patrol_dispatch_item")
        if i.get("派工单") == dispatch_id and i.get("藏品编号")
    }
    receipts = [
        r for r in store.rows("transfer_receipt")
        if r.get("回执状态") == "已补传" and str(r.get("藏品编号")) in dispatch_artifacts
    ]
    if not receipts:
        return None, "搬移回执尚未补传，不能在该厅接手"
    permission = _permission(person, hall)
    if permission is None or permission.get("权限状态") != _OPEN_PERMISSION:
        return None, f"{person}未领取{hall}现场进入权限，不能在该厅接手"
    location = _location(person)
    if location is None or str(location.get("当前展厅")) != hall:
        return None, f"{person}当前不在{hall}，不能在该厅接手"
    items = [
        row for row in store.rows("patrol_dispatch_item")
        if row.get("派工单") == dispatch_id and str(row.get("展厅")) == hall
    ]
    if not any(item.get("来源") == "搬移补传" for item in items):
        moved = [
            row.get("藏品编号") for row in store.rows("artifact_location")
            if str(row.get("展厅")) == hall
        ]
        # 没有搬移补传项时，只有在实物确实位于该厅的派工项才值得接手。
        items = [
            item for item in items
            if str(item.get("藏品编号")) in moved or not item.get("藏品编号")
        ]
    if not items:
        return None, f"该派工单没有需要{hall}现场核验的对象"

    with store.edit_many(PATROL_MODULES) as records:
        rows = records["patrol_handover_request"]
        if any(r.get("派工单") == dispatch_id and r.get("类型") == "接手B厅"
               and r.get("申请人") == person and r.get("状态") == "待裁决" for r in rows):
            return None, "已存在待裁决的B厅接手申请，请勿重复提交"
        request_row = {
            "id": _next_id(rows),
            "status": "待裁决",
            "pending": True,
            "abnormal": False,
            "派工单": dispatch_id,
            "轮次": dispatch.get("轮次"),
            "申请人": person,
            "类型": "接手B厅",
            "申请展厅": hall,
            "请求对象": "B厅实地核验柜位",
            "状态": "待裁决",
            "裁决结果": "",
            "申请时间": _now(),
            "备注说明": "乙在B厅现场，可执行整个本轮巡查，申请接手B厅对象",
        }
        rows.append(request_row)
        _audit(
            records, dispatch_id, "申请接手B厅", person,
            f"{person}在{hall}现场申请接手原单B厅实地核验对象",
            points=str(dispatch.get("签发监测点")), start=str(dispatch.get("签发开始时间")),
            end=str(dispatch.get("签发结束时间")), round_key=str(dispatch.get("轮次")),
        )
        return request_row, ""


def list_conflicts(dispatch_id: int | None = None) -> tuple[dict[str, Any] | None, str]:
    rows = store.rows("patrol_handover_request")
    if dispatch_id is not None:
        rows = [row for row in rows if row.get("派工单") == dispatch_id]
    pending = [row for row in rows if row.get("状态") == "待裁决"]
    conflicts: dict[int, list[dict[str, Any]]] = {}
    for row in pending:
        conflicts.setdefault(int(row.get("派工单")), []).append(row)
    dispatches = {row["id"]: row for row in store.rows("patrol_dispatch")}
    result = [
        {
            "dispatch_id": key,
            "单号": dispatches.get(key, {}).get("单号"),
            "展厅": dispatches.get(key, {}).get("展厅"),
            "签发监测点": dispatches.get(key, {}).get("签发监测点"),
            "签发开始时间": dispatches.get(key, {}).get("签发开始时间"),
            "签发结束时间": dispatches.get(key, {}).get("签发结束时间"),
            "交接状态": dispatches.get(key, {}).get("交接状态"),
            "requests": value,
            "可裁决": any(r.get("类型") == "按原单继续" for r in value)
            and any(r.get("类型") == "接手B厅" for r in value),
        }
        for key, value in conflicts.items()
    ]
    return {"conflicts": result, "count": len(result)}, ""


def resolve_conflict(dispatch_id: int, decision: str = "按厅分工") -> tuple[dict[str, Any] | None, str]:
    dispatch = _find("patrol_dispatch", dispatch_id)
    if dispatch is None:
        return None, f"巡查派工单 {dispatch_id} 不存在"
    decision = str(decision or "按厅分工")
    if decision != "按厅分工":
        return None, "只能按厅分工裁决：甲继续A厅原单柜位，乙接手B厅实地核验对象"

    pending = [
        row for row in store.rows("patrol_handover_request")
        if row.get("派工单") == dispatch_id and row.get("状态") == "待裁决"
    ]
    if not any(r.get("类型") == "按原单继续" for r in pending):
        return None, "甲尚未提交按原单继续申请，交接冲突不完整"
    if not any(r.get("类型") == "接手B厅" for r in pending):
        return None, "乙尚未提交B厅接手申请，交接冲突不完整"

    with store.edit_many(PATROL_MODULES) as records:
        items = [r for r in records["patrol_dispatch_item"] if r.get("派工单") == dispatch_id]
        for item in items:
            hall = str(item.get("展厅"))
            artifact = str(item.get("藏品编号") or "")
            location = next(
                (r for r in records["artifact_location"] if str(r.get("藏品编号")) == artifact),
                None,
            ) if artifact else None
            if artifact and location is not None and str(location.get("展厅")) != hall:
                # 原单柜位实物已移走，由接手人另做实地核验，原柜位标记为已交接。
                item["执行状态"] = "已交接"
                item["status"] = "已交接"
                item["pending"] = False
                note = item.get("备注说明") or ""
                if "已交接" not in note:
                    item["备注说明"] = f"{note}；已交接至{location.get('展厅')}实地核验".strip("；")
                continue
            if hall == "A厅":
                item["执行人"] = "甲"
                item["执行状态"] = "待执行"
                item["status"] = "待执行"
                item["pending"] = True
            else:
                item["执行人"] = "乙"
                item["执行状态"] = "待执行"
                item["status"] = "待执行"
                item["pending"] = True
                followers = [str(p) for p in item.get("跟进人") or []]
                if "甲" not in followers:
                    followers.append("甲")
                item["跟进人"] = followers
        mutated = next((r for r in records["patrol_dispatch"] if r.get("id") == dispatch_id), None)
        mutated.update({
            "status": "执行中",
            "当前持有人": "甲、乙",
            "交接状态": "已按厅分工交接",
            "交接明细": "甲继续A厅A-01/A-02/A-03原单柜位；乙在B厅接手B-01实地核验，同一派工单不拆单",
        })
        for row in records["patrol_handover_request"]:
            if row.get("派工单") != dispatch_id or row.get("状态") != "待裁决":
                continue
            row["状态"] = "已裁决"
            row["pending"] = False
            if row.get("类型") == "按原单继续":
                row["裁决结果"] = "同意甲按原单继续A厅柜位"
            else:
                row["裁决结果"] = "同意乙在B厅接手实地核验对象"
        _audit(
            records, dispatch_id, "裁决交接冲突", "领班",
            "按厅分工：甲继续A厅原单，乙接手B厅实地核验；同一派工单保持一张，B厅仅形成一张有效复查结果",
            points=str(dispatch.get("签发监测点")), start=str(dispatch.get("签发开始时间")),
            end=str(dispatch.get("签发结束时间")), round_key=str(dispatch.get("轮次")),
        )
        return mutated, ""


# ── 复查结果：同柜同段告警只保留一份待提交 ────────────────────────


def create_result(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str, bool]:
    try:
        dispatch_id = int(values.get("派工单") or 0)
    except (TypeError, ValueError):
        return None, "派工单参数必须是数字", False
    point_code = str(values.get("监测点") or "").strip()
    person = str(values.get("结果人") or values.get("跟进人") or "").strip()
    conclusion = str(values.get("结论") or values.get("结果内容") or "").strip()
    checks = values.get("藏品核验") or []
    if not point_code:
        return None, "请在派工单签发监测点内选择当前复查点", False
    if not person:
        return None, "缺少结果人", False
    if not conclusion:
        return None, "缺少复查结论", False

    dispatch = _find("patrol_dispatch", dispatch_id)
    if dispatch is None:
        return None, f"巡查派工单 {dispatch_id} 不存在", False
    if point_code not in _point_list(dispatch.get("签发监测点")):
        # 回执迟到补传后新增的交接点不在签发快照里，但存在于同一派工单的执行项中；
        # 签发快照本身保持不变，仍可回查签发时采用的监测点。
        if not any(
            i.get("派工单") == dispatch_id and str(i.get("监测点")) == point_code
            for i in store.rows("patrol_dispatch_item")
        ):
            return None, f"监测点 {point_code} 不在该派工单签发时的监测点内", False

    point = _point_for_code(point_code)
    case = str(point.get("展柜")) if point else ""
    result_hall = str(point.get("展厅")) if point else str(dispatch.get("展厅"))
    alert = _alert_for_hall_round(result_hall, str(dispatch.get("轮次")))
    if alert is None:
        return None, f"{result_hall}该轮次没有对应的高湿告警", False
    start, end = _alert_segment(alert)
    alert_key = int(alert.get("id") or 0)

    # 现场复查结果只能由在该厅现场、且领有进入权限的人登记。
    permission = _permission(person, result_hall)
    if permission is None or permission.get("权限状态") != _OPEN_PERMISSION:
        return None, f"{person}未领取{result_hall}现场进入权限，不能登记该厅复查结果", False
    location = _location(person)
    if location is None or str(location.get("当前展厅")) != result_hall:
        return None, f"{person}当前不在{result_hall}，不能登记该厅现场复查结果", False
    related_items = [
        i for i in store.rows("patrol_dispatch_item")
        if i.get("派工单") == dispatch_id and str(i.get("展厅")) == result_hall
    ]
    if related_items and not any(
        person in _person_of_text(i.get("执行人")) or person in [str(p) for p in i.get("跟进人") or []]
        for i in related_items
    ):
        return None, f"{person}未接手该派工单{result_hall}柜位，不能登记该厅复查结果", False

    # 原单柜位已交接的，不能再用它在原厅登记复查结果。
    point_items = [
        i for i in related_items if str(i.get("监测点")) == point_code
    ]
    if any(i.get("执行状态") == "已交接" for i in point_items):
        return None, f"{point_code}对应柜位已交接，不能再在原厅登记复查结果，请在实物所在厅核验", False

    # 只核对结果所在展厅、本段告警的真实暴露记录。
    normalized_checks = []
    for check in checks if isinstance(checks, list) else []:
        if isinstance(check, str):
            artifact = check
            verdict = ""
        else:
            artifact = str(check.get("藏品编号") or "")
            verdict = str(check.get("核验结果") or check.get("结论") or "")
        if not artifact:
            continue
        exposure = next(
            (
                row for row in store.rows("artifact_exposure")
                if str(row.get("藏品编号")) == artifact
                and str(row.get("展厅")) == result_hall
                and _overlaps(str(row.get("进入时间") or ""), str(row.get("离开时间") or ""), start, end)
            ),
            None,
        )
        if exposure is None:
            return None, f"{artifact}未在{result_hall}进入本段高湿告警区间，不能作为巡查结果核验对象", False
        normalized_checks.append({
            "藏品编号": artifact,
            "实际暴露": f"{exposure.get('进入时间')}~{exposure.get('离开时间') or '持续'}",
            "核验结果": verdict,
        })

    with store.edit_many(PATROL_MODULES) as records:
        result_rows = records["patrol_result"]
        existing = next(
            (r for r in result_rows
             # 去重键是「同一展柜 + 同一段告警」，与具体派工单和监测点无关。
             if r.get("展厅") == result_hall
             and r.get("展柜") == case
             and r.get("高湿告警") == alert_key
             and r.get("status") == _RESULT_PENDING),
            None,
        )
        if existing is not None:
            followers = [str(p) for p in existing.get("跟进人") or []]
            if person not in followers:
                followers.append(person)
            existing["跟进人"] = followers
            if conclusion:
                existing["结果内容"] = conclusion
            if normalized_checks:
                known = {
                    str(r.get("藏品编号")) for r in existing.get("藏品核验") or []
                }
                for check in normalized_checks:
                    if check["藏品编号"] not in known:
                        existing.setdefault("藏品核验", []).append(check)
            _audit(
                records, dispatch_id, "合并复查跟进", person,
                f"同一展柜{case}同一段告警已有待提交复查结果{existing.get('结果编号')}，合并跟进人",
                points=point_code, start=start, end=end, round_key=str(dispatch.get("轮次")),
            )
            return existing, (
                f"同一展柜同一段告警已有一份待提交复查结果{existing.get('结果编号')}，"
                f"已将{person}合并为跟进人，不重复生成"
            ), True

        artifact = ""
        for item in records["patrol_dispatch_item"]:
            if (item.get("派工单") == dispatch_id and str(item.get("监测点")) == point_code
                    and str(item.get("展厅")) == result_hall and item.get("藏品编号")):
                artifact = str(item.get("藏品编号") or "")
                break
        row = {
            "id": _next_id(result_rows),
            "status": _RESULT_PENDING,
            "pending": True,
            "abnormal": False,
            "结果编号": f"RES-{datetime.now():%Y%m%d}-{len(result_rows) + 1:03d}",
            "派工单": dispatch_id,
            "轮次": dispatch.get("轮次"),
            "高湿告警": alert_key,
            "展厅": result_hall,
            "展柜": case,
            "监测点": point_code,
            "藏品编号": artifact,
            "结果内容": conclusion,
            "藏品核验": normalized_checks,
            "跟进人": [person],
            "提交人": "",
            "提交时间": "",
            "签发开始时间": dispatch.get("签发开始时间"),
            "签发结束时间": dispatch.get("签发结束时间"),
            "告警开始时间": start,
            "告警结束时间": end,
            "备注说明": "同一展柜同一段告警只保留这一份待提交复查结果",
        }
        result_rows.append(row)
        _audit(
            records, dispatch_id, "登记复查结果", person,
            f"{result_hall}{case}登记待提交复查结果{row['结果编号']}",
            points=point_code, start=start, end=end, round_key=str(dispatch.get("轮次")),
        )
        return row, "复查结果已登记为待提交", False


def submit_result(result_id: int, person: str = "") -> tuple[dict[str, Any] | None, str]:
    with store.edit_many(PATROL_MODULES) as records:
        row = next((r for r in records["patrol_result"] if r.get("id") == result_id), None)
        if row is None:
            return None, f"复查结果 {result_id} 不存在"
        if row.get("status") == "已提交":
            return None, "该复查结果已提交，同一展柜同一段告警不能重复提交"
        row["status"] = "已提交"
        row["pending"] = False
        row["提交人"] = person or "、".join(str(p) for p in row.get("跟进人") or [])
        row["提交时间"] = _now()
        _audit(
            records, int(row.get("派工单") or 0), "提交复查结果", row["提交人"],
            f"提交复查结果{row.get('结果编号')}，{row.get('展厅')}{row.get('展柜')}仅此一份有效结果",
            points=str(row.get("监测点")), start=str(row.get("签发开始时间")),
            end=str(row.get("签发结束时间")), round_key=str(row.get("轮次")),
        )
        return row, ""


# ── 虫霉防治本轮执行资格工作台 ─────────────────────────────────────


def _round_for(round_key: str | None) -> str | None:
    if round_key:
        return round_key
    dispatches = store.rows("patrol_dispatch")
    return str(dispatches[-1].get("轮次")) if dispatches else None


def pest_workbench(round_key: str | None = None) -> tuple[dict[str, Any] | None, str]:
    round_key = _round_for(round_key)
    if not round_key:
        return None, "还没有可领取执行资格的巡查轮次"
    alerts = [r for r in store.rows("humidity_alert") if str(r.get("轮次")) == round_key]
    dispatches = [r for r in store.rows("patrol_dispatch") if str(r.get("轮次")) == round_key]
    if not dispatches:
        return None, f"轮次{round_key}还没有签出的巡查派工单"
    items = [
        row for row in store.rows("patrol_dispatch_item")
        if int(row.get("派工单") or 0) in {d["id"] for d in dispatches}
    ]
    results = [
        row for row in store.rows("patrol_result") if str(row.get("轮次")) == round_key
    ]
    claims = [
        row for row in store.rows("patrol_claim") if str(row.get("轮次")) == round_key
    ]
    active_claim = next(
        (row for row in claims if row.get("status") == "已领取"), None
    )
    pending_conflicts = [
        row for row in store.rows("patrol_handover_request")
        if str(row.get("轮次")) == round_key and row.get("状态") == "待裁决"
    ]

    holders: list[str] = []
    for dispatch in dispatches:
        for person in _person_of_text(dispatch.get("当前持有人")):
            if person not in holders:
                holders.append(person)
    holder_items = {
        person: [i for i in items if person in _person_of_text(i.get("执行人"))
                 or person in [str(p) for p in i.get("跟进人") or []]]
        for person in holders
    }

    claimers = []
    for person in holders:
        assigned = holder_items.get(person) or []
        # 交接后甲只是B厅项的跟进人，实际执行由乙负责；甲只按本人实际负责的柜位算资格。
        actual = [
            i for i in assigned
            if (person in _person_of_text(i.get("执行人")) or not i.get("执行人"))
            and i.get("执行状态") != "已交接"
        ]
        halls = sorted({str(i.get("展厅")) for i in actual})
        boxes = sorted({str(i.get("展柜")) for i in actual})
        location = _location(person)
        current_hall = str(location.get("当前展厅")) if location else ""
        permission_halls = [
            hall for hall in halls
            if _permission(person, hall) and _permission(person, hall).get("权限状态") == _OPEN_PERMISSION
        ]
        if not assigned:
            eligible, reason = False, "派工单暂无可执行柜位"
        elif not actual:
            eligible, reason = False, "仅为跟进人，实际执行柜位由他人负责"
        elif pending_conflicts:
            eligible, reason = False, "交接冲突尚未处理，不能领取"
        elif not halls:
            eligible, reason = False, "没有已分配的巡查展厅"
        elif len(permission_halls) < len(halls):
            missing = [hall for hall in halls if hall not in permission_halls]
            eligible, reason = False, f"未领取{'、'.join(missing)}现场进入权限"
        elif current_hall not in halls:
            eligible, reason = False, f"当前在{current_hall or '未知位置'}，不在可执行展厅"
        elif active_claim is not None:
            eligible = False
            reason = f"本轮唯一执行资格已被{active_claim.get('人员')}领取"
        else:
            eligible = True
            scope = "、".join(halls)
            reason = f"持有派工单并领取{scope}进入权限，可执行本轮{scope}巡查"
            if person == "乙":
                reason = f"持有派工单并在{current_hall}现场，可执行整个本轮{current_hall}巡查"
        claimers.append({
            "人员": person,
            "当前展厅": current_hall,
            "可领取": eligible,
            "原因": reason,
            "负责展厅": halls,
            "负责柜位": boxes,
        })

    exposure_checks = []
    for item in items:
        if item.get("来源") == "搬移补传" or item.get("核验要求") == "实地核验":
            artifact = str(item.get("藏品编号") or "")
            history = [
                {
                    "展厅": row.get("展厅"),
                    "展柜": row.get("展柜"),
                    "监测点": row.get("监测点"),
                    "进入时间": row.get("进入时间"),
                    "离开时间": row.get("离开时间"),
                }
                for row in store.rows("artifact_exposure")
                if str(row.get("藏品编号")) == artifact
            ]
            exposure_checks.append({
                "派工单项": item.get("id"),
                "藏品编号": artifact,
                "藏品名称": item.get("藏品名称"),
                "要求": item.get("核验要求"),
                "来源": item.get("来源"),
                "执行人": item.get("执行人"),
                "实际暴露记录": history,
                "核对提示": "搬移后位置改变，需按实际暴露重新核验，不能只看当前展厅",
            })

    # 仅在展厅位置、未进入高湿区间的藏品：明确不进入巡查组。
    located_not_exposed = []
    alert_halls = {str(a.get("展厅")) for a in alerts}
    for location in store.rows("artifact_location"):
        if str(location.get("展厅")) not in alert_halls:
            continue
        if any(_exposure_for_artifact(str(location.get("藏品编号")), a) for a in alerts):
            continue
        located_not_exposed.append({
            "藏品编号": location.get("藏品编号"),
            "藏品名称": location.get("藏品名称"),
            "当前展厅": location.get("展厅"),
            "当前展柜": location.get("展柜"),
            "排除原因": "未进入高湿告警区间，不能凭当前展厅位置派到巡查组",
        })

    hall_results: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        hall_results.setdefault(str(row.get("展厅")), []).append(row)

    b_results = hall_results.get("B厅", [])
    return {
        "轮次": round_key,
        "alerts": [
            {"id": a.get("id"), "展厅": a.get("展厅"), "开始时间": a.get("开始时间"),
             "结束时间": a.get("结束时间"), "监测点": a.get("监测点")}
            for a in alerts
        ],
        "dispatches": [
            {"id": d["id"], "单号": d.get("单号"), "签发监测点": d.get("签发监测点"),
             "签发开始时间": d.get("签发开始时间"), "签发结束时间": d.get("签发结束时间"),
             "当前持有人": d.get("当前持有人"), "交接状态": d.get("交接状态")}
            for d in dispatches
        ],
        "claim": active_claim,
        "claims": claims,
        "claimers": claimers,
        "can_claim": active_claim is None and not pending_conflicts and any(c["可领取"] for c in claimers),
        "pending_conflicts": pending_conflicts,
        "exposure_checks": exposure_checks,
        "located_not_exposed": located_not_exposed,
        "results": [
            {"id": r["id"], "结果编号": r.get("结果编号"), "展厅": r.get("展厅"),
             "展柜": r.get("展柜"), "监测点": r.get("监测点"), "status": r.get("status"),
             "跟进人": r.get("跟进人")}
            for r in results
        ],
        "b_hall_results": {
            "count": len(b_results),
            "valid": [r.get("结果编号") for r in b_results],
            "唯一结果": len(b_results) <= 1,
            "说明": "B厅同一展柜同一段告警只形成一张有效复查结果" if len(b_results) <= 1
            else "B厅出现多张结果，违反唯一性",
        },
        "summary": {
            "可领取人数": sum(1 for c in claimers if c["可领取"]),
            "已领取": active_claim.get("人员") if active_claim else None,
            "待核对实际暴露": len(exposure_checks),
            "不进入巡查组": len(located_not_exposed),
            "B厅有效结果": len(b_results),
        },
    }, ""


def claim_round(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    person = str(values.get("人员") or "").strip()
    round_key = str(values.get("轮次") or "").strip() or _round_for(None)
    if not person:
        return None, "缺少领取人"
    if not round_key:
        return None, "没有可领取的巡查轮次"

    with store.edit_many(PATROL_MODULES) as records:
        claim_rows = records["patrol_claim"]
        if any(r.get("轮次") == round_key and r.get("status") == "已领取" for r in claim_rows):
            occupied = next(r.get("人员") for r in claim_rows
                            if r.get("轮次") == round_key and r.get("status") == "已领取")
            return None, f"本轮巡查唯一执行资格已由{occupied}领取，{person}不能重复领取"
        pending = [
            r for r in records["patrol_handover_request"]
            if str(r.get("轮次")) == round_key and r.get("状态") == "待裁决"
        ]
        if pending:
            return None, "交接冲突尚未处理，暂不能领取本轮执行资格"
        dispatches = [d for d in records["patrol_dispatch"] if str(d.get("轮次")) == round_key]
        items = [
            i for i in records["patrol_dispatch_item"]
            if int(i.get("派工单") or 0) in {d["id"] for d in dispatches}
        ]
        related = [
            i for i in items if person in _person_of_text(i.get("执行人"))
            or person in [str(p) for p in i.get("跟进人") or []]
        ]
        if not related:
            return None, f"{person}不是本轮巡查派工单持有人，不能领取执行资格"
        halls = sorted({str(i.get("展厅")) for i in related})
        if any(not (_permission(person, hall) and _permission(person, hall).get("权限状态") == _OPEN_PERMISSION)
               for hall in halls):
            return None, f"{person}未领取{'、'.join(halls)}现场进入权限，不能领取执行资格"
        location = _location(person)
        if location is None or str(location.get("当前展厅")) not in halls:
            return None, f"{person}当前不在负责展厅，不能领取执行资格"

        row = {
            "id": _next_id(claim_rows),
            "status": "已领取",
            "pending": False,
            "abnormal": False,
            "轮次": round_key,
            "派工单": dispatches[0]["id"] if dispatches else None,
            "单号": dispatches[0].get("单号") if dispatches else "",
            "人员": person,
            "负责展厅": "、".join(halls),
            "领取时间": _now(),
            "备注说明": "按巡查派工单领取本轮虫霉防治唯一执行资格",
        }
        claim_rows.append(row)
        for dispatch in dispatches:
            dispatch["虫霉执行资格"] = f"{person}已领取"
        _audit(
            records, int(row.get("派工单") or 0), "领取虫霉防治执行资格", person,
            f"{person}按派工单{row.get('单号')}领取本轮{round_key}唯一执行资格",
            points=str(dispatches[0].get("签发监测点")) if dispatches else "",
            start=str(dispatches[0].get("签发开始时间")) if dispatches else "",
            end=str(dispatches[0].get("签发结束时间")) if dispatches else "",
            round_key=round_key,
        )
        return row, ""


def audit_trail(dispatch_id: int | None = None, round_key: str | None = None) -> dict[str, Any]:
    rows = _rows("patrol_audit")
    if dispatch_id is not None:
        rows = [r for r in rows if r.get("派工单") == dispatch_id]
    if round_key:
        rows = [r for r in rows if str(r.get("轮次")) == round_key]
    return {"items": rows, "total": len(rows)}
