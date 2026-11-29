"""矿山安全监察管理平台 — 跨模块业务规则引擎。

实现10条真实跨模块数据流、业务规则校验和3类岗位准入规则。
所有规则通过 store 读写内存数据，不引入外部依赖。
"""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta
from typing import Any

from app.store import store


# ---------------------------------------------------------------------------
# Gas concentration thresholds
# ---------------------------------------------------------------------------
GAS_ALERT_THRESHOLD = 1.0        # 瓦斯浓度 >= 1.0% 触发预警
GAS_EMERGENCY_THRESHOLD = 1.5    # 瓦斯浓度 >= 1.5% 触发紧急停产
CO_ALERT_THRESHOLD = 24          # 一氧化碳 >= 24ppm 触发报警

# License expiry window
LICENSE_EXPIRY_WARNING_DAYS = 30

# Rectification deadline tolerance
RECTIFY_OVERDUE_DAYS = 0         # 超过整改期限即标记逾期


# ===========================================================================
# Cross-module flow 1: 矿山登记 → 证照管理 → 井巷设计
# ===========================================================================

def flow_mine_to_license(mine_id: int) -> dict[str, Any]:
    """检查矿山登记状态以决定证照管理是否可确认。"""
    mine = store.find("mine_register", mine_id)
    if mine is None:
        return {"ok": False, "message": f"矿山 {mine_id} 不存在", "mine": None}
    if mine.get("status") != "已确认":
        return {"ok": False, "message": f"矿山 {mine.get('矿山名称')} 尚未确认，无法颁发证照", "mine": mine}
    return {"ok": True, "message": "", "mine": mine}


def flow_license_to_shaft(mine_id: int) -> dict[str, Any]:
    """井巷设计前提：矿山已确认且持有效证照。"""
    mine_result = flow_mine_to_license(mine_id)
    if not mine_result["ok"]:
        return mine_result
    # 检查有效证照（通过 mine_id 字段匹配）
    licenses = [
        row for row in store.rows("license_mgr")
        if row.get("mine_id") == mine_id and row.get("status") == "已确认"
    ]
    if not licenses:
        return {"ok": False, "message": f"矿山没有有效证照，无法进行井巷设计", "mine": mine_result["mine"]}
    return {"ok": True, "message": "", "mine": mine_result["mine"], "licenses": licenses}


# ===========================================================================
# Cross-module flow 2: 井巷设计 → 通风系统 → 瓦斯监测
# ===========================================================================

def flow_shaft_to_ventilation(shaft_id: int) -> dict[str, Any]:
    """通风系统仅对井巷设计中已确认的巷道生效。"""
    shaft = store.find("shaft_plan", shaft_id)
    if shaft is None:
        return {"ok": False, "message": f"巷道方案 {shaft_id} 不存在"}
    if shaft.get("status") != "已确认":
        return {"ok": False, "message": f"巷道方案 {shaft.get('巷道类型')} 尚未确认"}
    return {"ok": True, "message": "", "shaft": shaft}


def flow_ventilation_to_gas(vent_id: int) -> dict[str, Any]:
    """瓦斯监测点引用通风分区，仅已确认通风方案有效。"""
    vent = store.find("ventilation", vent_id)
    if vent is None:
        return {"ok": False, "message": f"通风方案 {vent_id} 不存在"}
    if vent.get("status") != "已确认":
        return {"ok": False, "message": f"通风方案尚未确认"}
    return {"ok": True, "message": "", "ventilation": vent}


# ===========================================================================
# Cross-module flow 3: 瓦斯监测 → 巡检计划 → 巡检记录
# ===========================================================================

def check_gas_thresholds() -> list[dict[str, Any]]:
    """检查所有已确认的瓦斯监测记录，返回超阈值记录列表。"""
    alerts: list[dict[str, Any]] = []
    for row in store.rows("gas_monitor"):
        if row.get("status") != "已确认":
            continue
        try:
            gas_val = float(str(row.get("瓦斯浓度", "0")).replace("%", ""))
        except ValueError:
            gas_val = 0
        try:
            co_val = float(str(row.get("一氧化碳", "0")))
        except ValueError:
            co_val = 0

        level = "normal"
        if gas_val >= GAS_EMERGENCY_THRESHOLD:
            level = "emergency"
        elif gas_val >= GAS_ALERT_THRESHOLD:
            level = "alert"
        elif co_val >= CO_ALERT_THRESHOLD:
            level = "co_alert"

        if level != "normal":
            alerts.append({**row, "alert_level": level, "gas_value": gas_val, "co_value": co_val})
    return alerts


def gas_trigger_inspect_plan(gas_id: int) -> dict[str, Any]:
    """瓦斯超阈值自动生成巡检计划。"""
    gas = store.find("gas_monitor", gas_id)
    if gas is None:
        return {"ok": False, "message": f"监测记录 {gas_id} 不存在"}
    if gas.get("status") != "已确认":
        return {"ok": False, "message": "监测记录未确认"}

    try:
        gas_val = float(str(gas.get("瓦斯浓度", "0")).replace("%", ""))
    except ValueError:
        gas_val = 0

    if gas_val < GAS_ALERT_THRESHOLD:
        return {"ok": False, "message": f"瓦斯浓度 {gas_val}% 未达预警阈值"}

    # 自动生成巡检计划
    plans = store.rows("inspect_plan")
    new_id = max((int(row.get("id", 0)) for row in plans), default=0) + 1
    plan = {
        "id": new_id,
        "巡检区域": f"{gas.get('监测位置', '')} 瓦斯预警巡检",
        "巡检项目": "瓦斯浓度、一氧化碳浓度、通风状态",
        "计划日期": date.today().isoformat(),
        "检查班组": "安监班组A",
        "登记编号": f"INSP-G{gas_id}",
        "负责人": gas.get("负责人", "安监员"),
        "生效版本": "v1",
        "备注说明": f"由瓦斯监测记录 {gas_id} 自动触发（浓度 {gas_val}%）",
        "status": "已确认",
        "pending": False,
        "abnormal": gas_val >= GAS_EMERGENCY_THRESHOLD,
        "trigger_gas_id": gas_id,
    }
    plans.append(plan)
    return {"ok": True, "message": f"已自动生成巡检计划 {new_id}", "plan": plan}


# ===========================================================================
# Cross-module flow 4: 巡检记录 → 隐患整改
# ===========================================================================

def inspect_log_to_hazard(log_id: int) -> dict[str, Any]:
    """巡检记录中检查结论为不合格时，自动生成隐患整改记录。"""
    log = store.find("inspect_log", log_id)
    if log is None:
        return {"ok": False, "message": f"巡检记录 {log_id} 不存在"}
    if log.get("status") != "已确认":
        return {"ok": False, "message": "巡检记录未确认"}

    conclusion = str(log.get("检查结论", ""))
    if "合格" in conclusion and "不合格" not in conclusion:
        return {"ok": False, "message": "巡检结论合格，无需生成隐患"}

    # 自动创建隐患整改
    hazards = store.rows("hazard_rectify")
    new_id = max((int(row.get("id", 0)) for row in hazards), default=0) + 1
    hazard = {
        "id": new_id,
        "隐患描述": f"{log.get('检查点位', '')}：{log.get('问题描述', '检查不合格')}",
        "风险等级": "高风险" if log.get("abnormal") else "中风险",
        "整改措施": "立即停止作业，进行隐患排查与整改",
        "整改期限": (date.today() + timedelta(days=7)).isoformat(),
        "登记编号": f"HAZA-L{log_id}",
        "负责人": log.get("负责人", "安监员"),
        "生效版本": "v1",
        "备注说明": f"由巡检记录 {log_id} 自动生成",
        "status": "草稿",
        "pending": True,
        "abnormal": log.get("abnormal", False),
        "source_inspect_log_id": log_id,
    }
    hazards.append(hazard)
    return {"ok": True, "message": f"已自动生成隐患整改 {new_id}", "hazard": hazard}


# ===========================================================================
# Cross-module flow 5: 隐患整改 → 整改验收
# ===========================================================================

def verify_hazard_rectify(hazard_id: int) -> dict[str, Any]:
    """整改验收关联隐患整改，每个隐患只能验收一次。"""
    hazard = store.find("hazard_rectify", hazard_id)
    if hazard is None:
        return {"ok": False, "message": f"隐患单 {hazard_id} 不存在"}
    if hazard.get("status") != "已确认":
        return {"ok": False, "message": "隐患尚未整改完成，不可验收"}

    # 检查是否已有验收记录
    for row in store.rows("rectify_verify"):
        if str(row.get("登记编号", "")) == f"RECT-H{hazard_id}":
            return {"ok": False, "message": f"隐患单 {hazard_id} 已有验收记录", "existing": row}

    return {"ok": True, "message": "", "hazard": hazard}


# ===========================================================================
# Cross-module flow 6: 应急预案 → 演练记录 → 安全培训
# ===========================================================================

def flow_plan_to_drill(plan_id: int) -> dict[str, Any]:
    """演练记录关联应急预案，仅已确认预案可执行演练。"""
    plan = store.find("emergency_plan", plan_id)
    if plan is None:
        return {"ok": False, "message": f"应急预案 {plan_id} 不存在"}
    if plan.get("status") != "已确认":
        return {"ok": False, "message": "应急预案尚未确认"}
    return {"ok": True, "message": "", "plan": plan}


def drill_to_training(drill_id: int) -> dict[str, Any]:
    """演练评估得分低于60分或参演人数不足时，建议安排安全培训。"""
    drill = store.find("drill_record", drill_id)
    if drill is None:
        return {"ok": False, "message": f"演练记录 {drill_id} 不存在"}
    if drill.get("status") != "已确认":
        return {"ok": False, "message": "演练记录未确认"}

    try:
        score = float(str(drill.get("评估得分", "0")))
    except ValueError:
        score = 0

    try:
        participants = int(str(drill.get("参演人数", "0")))
    except ValueError:
        participants = 0

    needs_training = score < 60 or participants < 10
    reason = ""
    if score < 60:
        reason += f"演练得分 {score} 低于60分；"
    if participants < 10:
        reason += f"参演人数 {participants} 不足10人；"

    return {
        "ok": True,
        "needs_training": needs_training,
        "reason": reason.strip("；"),
        "drill": drill,
    }


# ===========================================================================
# Cross-module flow 7: 设备检测 → 物资供应
# ===========================================================================

def equip_inspect_to_supply(inspect_id: int) -> dict[str, Any]:
    """设备检测不合格时自动生成物资供应申请。"""
    insp = store.find("equip_inspect", inspect_id)
    if insp is None:
        return {"ok": False, "message": f"检测记录 {inspect_id} 不存在"}
    if insp.get("status") != "已确认":
        return {"ok": False, "message": "检测记录未确认"}

    result = str(insp.get("检测结果", ""))
    if "合格" in result and "不合格" not in result:
        return {"ok": False, "message": "设备检测合格，无需补充物资"}

    # 自动生成物资申请
    supplies = store.rows("supply_chain")
    new_id = max((int(row.get("id", 0)) for row in supplies), default=0) + 1
    supply = {
        "id": new_id,
        "物资名称": f"{insp.get('设备名称', '')} 备件及维修材料",
        "规格型号": f"检测问题: {result}",
        "申请数量": 1,
        "紧急程度": "紧急" if insp.get("abnormal") else "普通",
        "登记编号": f"SUPP-E{inspect_id}",
        "负责人": insp.get("负责人", "矿长"),
        "生效版本": "v1",
        "备注说明": f"由设备检测记录 {inspect_id} 自动生成",
        "status": "草稿",
        "pending": True,
        "abnormal": insp.get("abnormal", False),
        "source_equip_inspect_id": inspect_id,
    }
    supplies.append(supply)
    return {"ok": True, "message": f"已自动生成物资申请 {new_id}", "supply": supply}


# Cross-module flow 8: 事故上报 → 隐患整改 → 闭坑审查
# ===========================================================================

def accident_to_hazard(accident_id: int) -> dict[str, Any]:
    """事故上报后自动创建相关隐患整改项。"""
    acc = store.find("accident_log", accident_id)
    if acc is None:
        return {"ok": False, "message": f"事故记录 {accident_id} 不存在"}
    if acc.get("status") != "已确认":
        return {"ok": False, "message": "事故记录未确认"}

    hazards = store.rows("hazard_rectify")
    new_id = max((int(row.get("id", 0)) for row in hazards), default=0) + 1
    hazard = {
        "id": new_id,
        "隐患描述": f"事故 {acc.get('事故类型', '')} 相关隐患排查 ({acc.get('初步原因', '')})",
        "风险等级": "高风险",
        "整改措施": f"针对事故原因 {acc.get('初步原因', '')} 进行全面排查整改",
        "整改期限": (date.today() + timedelta(days=3)).isoformat(),
        "登记编号": f"HAZA-A{accident_id}",
        "负责人": acc.get("负责人", "安监员"),
        "生效版本": "v1",
        "备注说明": f"由事故记录 {accident_id} 自动生成",
        "status": "已确认",
        "pending": False,
        "abnormal": True,
        "source_accident_id": accident_id,
    }
    hazards.append(hazard)
    return {"ok": True, "message": f"已自动生成隐患整改 {new_id}", "hazard": hazard}


def check_closure_prerequisites() -> dict[str, Any]:
    """闭坑审查前置条件检查。"""
    # 1) 所有隐患整改必须已完成
    open_hazards = [
        row for row in store.rows("hazard_rectify")
        if row.get("status") in ("草稿", "待确认")
    ]

    # 2) 检查是否有未处理事故
    open_accidents = [
        row for row in store.rows("accident_log")
        if row.get("status") not in ("已确认", "已撤回")
    ]

    # 3) 环评记录是否全部达标
    env_records = store.rows("env_impact")
    env_failures = [
        row for row in env_records
        if str(row.get("达标状况", "")) != "达标"
    ]

    can_close = len(open_hazards) == 0 and len(open_accidents) == 0 and len(env_failures) == 0

    blockers: list[str] = []
    if open_hazards:
        blockers.append(f"有 {len(open_hazards)} 条隐患未整改完成")
    if open_accidents:
        blockers.append(f"有 {len(open_accidents)} 条事故未结案")
    if env_failures:
        blockers.append(f"有 {len(env_failures)} 条环评不达标")

    return {
        "can_close": can_close,
        "blockers": blockers,
        "open_hazards": len(open_hazards),
        "open_accidents": len(open_accidents),
        "env_failures": len(env_failures),
    }


# ===========================================================================
# Cross-module flow 9: 环境影响 → 闭坑审查
# ===========================================================================

def env_for_closure(mine_id: int) -> dict[str, Any]:
    """获取指定矿山的环评汇总数据，供闭坑审查使用。"""
    env_rows = store.rows("env_impact")
    mine_env = [
        row for row in env_rows
        if row.get("mine_id") == mine_id
    ]
    compliant = [row for row in mine_env if str(row.get("达标状况", "")) == "达标"]
    non_compliant = [row for row in mine_env if str(row.get("达标状况", "")) != "达标"]

    return {
        "ok": True,
        "mine_id": mine_id,
        "total": len(mine_env),
        "compliant": len(compliant),
        "non_compliant": len(non_compliant),
        "can_proceed": len(non_compliant) == 0,
        "records": mine_env,
    }


# ===========================================================================
# Cross-module flow 10: 班前会管理 → 巡检计划
# ===========================================================================

def foreman_to_inspect(foreman_id: int) -> dict[str, Any]:
    """根据班前会出勤情况分配巡检人员。"""
    foreman = store.find("foreman_shift", foreman_id)
    if foreman is None:
        return {"ok": False, "message": f"班前记录 {foreman_id} 不存在"}
    if foreman.get("status") != "已确认":
        return {"ok": False, "message": "班前记录未确认"}

    try:
        shift_enrollment = int(str(foreman.get("出勤人数", "0")))
    except ValueError:
        shift_enrollment = 0

    work_area = str(foreman.get("作业面", ""))

    if shift_enrollment < 3:
        return {"ok": False, "message": f"出勤人数 {shift_enrollment} 不足，无法分配巡检任务", "available": shift_enrollment}

    # 按出勤人数创建巡检计划
    inspect_teams = max(1, shift_enrollment // 3)
    plans = store.rows("inspect_plan")
    created: list[dict[str, Any]] = []
    for i in range(inspect_teams):
        new_id = max((int(row.get("id", 0)) for row in plans), default=0) + 1
        plan = {
            "id": new_id,
            "巡检区域": f"{work_area} 第{i+1}组区域",
            "巡检项目": "安全设施、通风状态、瓦斯浓度",
            "计划日期": date.today().isoformat(),
            "检查班组": f"班次{i+1}组",
            "登记编号": f"INSP-F{foreman_id}-{i+1}",
            "负责人": foreman.get("负责人", "安监员"),
            "生效版本": "v1",
            "备注说明": f"由班前会记录 {foreman_id} 出勤 {shift_enrollment} 人自动分配",
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "source_foreman_id": foreman_id,
        }
        plans.append(plan)
        created.append(plan)

    return {
        "ok": True,
        "message": f"已创建 {len(created)} 个巡检计划",
        "plans": created,
        "available": shift_enrollment,
    }


# ===========================================================================
# Cross-module flow 11: 物资供应 → 备件签收 → 设备复检
# ===========================================================================
#
# 仓管对已审批的物资申请导入备件签收单（回传实发件数与签收批次），
# 出具复检备件签收依据；设备检测办理复检时据此核销。更正导入按签收批次
# 冲正旧记录，有效实发以最新有效记录为准，不做累加。核销在锁内原子完成，
# 并发复检抢同一件备品时只受理一笔；未满足的复检落入物资待处理清单，
# 等补齐后可以继续。

RECEIPT_LOCK = threading.Lock()

RECEIPT_TYPES = ("原始", "更正")
RECEIPT_ACTIVE = "有效"
RECEIPT_SUPERSEDED = "已冲正"
REINSPECT_DONE = "已完成"
REINSPECT_PENDING = "待补齐"


def _receipt_rows() -> list[dict[str, Any]]:
    return store.aux_rows("supply_receipts")


def _reinspection_rows() -> list[dict[str, Any]]:
    return store.aux_rows("reinspect_requests")


def _find_supply_by_code(code: str) -> dict[str, Any] | None:
    for row in store.rows("supply_chain"):
        if str(row.get("登记编号", "")) == code:
            return row
    return None


def _effective_receipts(supply_id: int) -> list[dict[str, Any]]:
    return [
        row for row in _receipt_rows()
        if int(row.get("supply_id", 0)) == supply_id and row.get("状态") == RECEIPT_ACTIVE
    ]


def _consumed_qty(supply_id: int) -> int:
    """已核销合计：含已冲正记录上的历史核销，保证冲正后总量不重复计。"""
    return sum(
        int(row.get("已核销数量", 0))
        for row in _receipt_rows()
        if int(row.get("supply_id", 0)) == supply_id
    )


def _available_qty(supply_id: int) -> int:
    """可用备件 = 有效签收实发合计 − 全部历史核销合计。"""
    effective = sum(int(row.get("实发数量", 0)) for row in _effective_receipts(supply_id))
    return effective - _consumed_qty(supply_id)


def import_supply_receipt(values: dict[str, Any]) -> dict[str, Any]:
    """仓管导入备件签收单：原始导入或更正导入（冲正同签收批次旧记录）。"""
    code = str(values.get("申请编号", "")).strip()
    spec = str(values.get("规格型号", "")).strip()
    batch = str(values.get("签收批次", "")).strip()
    attachment = str(values.get("附件名称", "")).strip()
    kind = str(values.get("记录类型", "")).strip() or "原始"
    if not code or not batch or not spec:
        return {"ok": False, "message": "申请编号、规格型号、签收批次均为必填"}
    try:
        qty = int(str(values.get("实发数量", "")).strip())
    except ValueError:
        return {"ok": False, "message": "实发数量必须是正整数"}
    if qty <= 0:
        return {"ok": False, "message": "实发数量必须是正整数"}
    if kind not in RECEIPT_TYPES:
        return {"ok": False, "message": "记录类型必须是「原始」或「更正」"}

    supply = _find_supply_by_code(code)
    if supply is None:
        return {"ok": False, "message": f"未找到物资申请 {code}，签收导入必须匹配物资申请编号"}
    if supply.get("status") != "已确认":
        return {"ok": False, "message": f"物资申请 {code} 尚未审批，不能导入签收单"}
    if str(supply.get("规格型号", "")) != spec:
        return {
            "ok": False,
            "message": f"规格型号 {spec} 与物资申请 {code} 的规格 {supply.get('规格型号')} 不一致",
        }

    with RECEIPT_LOCK:
        rows = _receipt_rows()
        active = [
            row for row in rows
            if row.get("申请编号") == code
            and row.get("签收批次") == batch
            and row.get("状态") == RECEIPT_ACTIVE
        ]
        if kind == "原始" and active:
            return {
                "ok": False,
                "message": f"签收批次 {batch} 已有有效签收单 {active[0]['回执编号']}，请改用更正导入",
            }
        if kind == "更正" and not active:
            return {"ok": False, "message": f"签收批次 {batch} 没有可更正的有效签收单"}

        superseded: list[str] = []
        if kind == "更正":
            for row in active:
                row["状态"] = RECEIPT_SUPERSEDED
                superseded.append(str(row["回执编号"]))

        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        receipt = {
            "id": new_id,
            "回执编号": f"RCPT-{new_id:04d}",
            "申请编号": code,
            "supply_id": int(supply["id"]),
            "规格型号": spec,
            "签收批次": batch,
            "实发数量": qty,
            "已核销数量": 0,
            "附件名称": attachment or f"{batch}.pdf",
            "记录类型": kind,
            "状态": RECEIPT_ACTIVE,
            "导入时间": datetime.now().isoformat(timespec="seconds"),
        }
        rows.append(receipt)
        available = _available_qty(int(supply["id"]))

    message = f"签收单 {receipt['回执编号']} 已导入，批次 {batch} 有效实发 {qty} 件"
    if superseded:
        message += f"，已冲正 {'、'.join(superseded)}"
    return {
        "ok": True,
        "message": message,
        "receipt": receipt,
        "superseded": superseded,
        "批次有效实发": qty,
        "申请可用数量": available,
    }


def list_supply_receipts(
    *,
    supply_code: str | None = None,
    batch: str | None = None,
    receipt_no: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """按实际回执查询签收记录：原文件与补录（更正）记录都能查到。"""
    rows = list(_receipt_rows())
    if supply_code:
        rows = [row for row in rows if row.get("申请编号") == supply_code]
    if batch:
        rows = [row for row in rows if row.get("签收批次") == batch]
    if receipt_no:
        rows = [row for row in rows if row.get("回执编号") == receipt_no]
    if status:
        rows = [row for row in rows if row.get("状态") == status]
    return sorted(rows, key=lambda row: int(row.get("id", 0)))


def supply_receipt_basis(supply_id: int | None = None) -> list[dict[str, Any]]:
    """复检备件签收依据：按申请+签收批次汇总有效实发、已核销与可用数量。"""
    basis: list[dict[str, Any]] = []
    for supply in store.rows("supply_chain"):
        sid = int(supply.get("id", 0))
        if supply_id is not None and sid != supply_id:
            continue
        receipts = [row for row in _receipt_rows() if int(row.get("supply_id", 0)) == sid]
        if not receipts:
            continue
        batches: dict[str, dict[str, Any]] = {}
        for row in receipts:
            slot = batches.setdefault(str(row["签收批次"]), {
                "签收批次": row["签收批次"],
                "有效回执": "",
                "有效实发": 0,
                "已核销": 0,
                "记录数": 0,
            })
            slot["记录数"] += 1
            slot["已核销"] += int(row.get("已核销数量", 0))
            if row.get("状态") == RECEIPT_ACTIVE:
                slot["有效回执"] = row["回执编号"]
                slot["有效实发"] = int(row.get("实发数量", 0))
        batch_items = []
        for slot in batches.values():
            slot["可用"] = slot["有效实发"] - slot["已核销"]
            batch_items.append(slot)
        try:
            applied = int(str(supply.get("申请数量", "0")))
        except ValueError:
            applied = 0
        basis.append({
            "supply_id": sid,
            "申请编号": supply.get("登记编号"),
            "物资名称": supply.get("物资名称"),
            "规格型号": supply.get("规格型号"),
            "申请数量": applied,
            "有效实发": sum(item["有效实发"] for item in batch_items),
            "已核销": sum(item["已核销"] for item in batch_items),
            "可用数量": _available_qty(sid),
            "批次": batch_items,
        })
    return basis


def _allocate_receipts(supply_id: int, qty: int) -> list[dict[str, Any]]:
    """按导入先后从有效签收单核销数量（须在 RECEIPT_LOCK 内调用）。"""
    allocations: list[dict[str, Any]] = []
    remaining = qty
    ordered = sorted(_effective_receipts(supply_id), key=lambda row: int(row.get("id", 0)))
    for receipt in ordered:
        free = int(receipt.get("实发数量", 0)) - int(receipt.get("已核销数量", 0))
        if free <= 0:
            continue
        take = min(free, remaining)
        receipt["已核销数量"] = int(receipt.get("已核销数量", 0)) + take
        allocations.append({
            "回执编号": receipt["回执编号"],
            "签收批次": receipt["签收批次"],
            "数量": take,
        })
        remaining -= take
        if remaining == 0:
            break
    return allocations


def submit_reinspection(values: dict[str, Any]) -> dict[str, Any]:
    """值班员在设备旁提交复检：核销复检备件签收依据，结果落到物资待处理清单。"""
    try:
        equip_id = int(values.get("equip_inspect_id", 0))
        supply_id = int(values.get("supply_id", 0))
        qty = int(str(values.get("需求数量", 1)))
    except (TypeError, ValueError):
        return {"ok": False, "message": "复检参数不完整：需要检测记录、物资申请与需求数量"}
    if qty <= 0:
        return {"ok": False, "message": "需求数量必须是正整数"}

    insp = store.find("equip_inspect", equip_id)
    if insp is None:
        return {"ok": False, "message": f"检测记录 {equip_id} 不存在"}
    supply = store.find("supply_chain", supply_id)
    if supply is None:
        return {"ok": False, "message": f"物资申请 {supply_id} 不存在"}
    if supply.get("status") != "已确认":
        return {"ok": False, "message": "物资申请尚未审批，没有可核销的签收依据"}

    with RECEIPT_LOCK:
        available = _available_qty(supply_id)
        allocations: list[dict[str, Any]] = []
        granted = 0
        if available >= qty:
            allocations = _allocate_receipts(supply_id, qty)
            granted = qty
        rows = _reinspection_rows()
        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        now = datetime.now().isoformat(timespec="seconds")
        record = {
            "id": new_id,
            "复检编号": f"REINSP-{new_id:04d}",
            "equip_inspect_id": equip_id,
            "设备名称": insp.get("设备名称", ""),
            "supply_id": supply_id,
            "申请编号": supply.get("登记编号", ""),
            "需求数量": qty,
            "已核销数量": granted,
            "状态": REINSPECT_DONE if granted == qty else REINSPECT_PENDING,
            "核销明细": allocations,
            "提交时间": now,
            "完成时间": now if granted == qty else "",
        }
        rows.append(record)

    if granted == qty:
        return {
            "ok": True,
            "message": f"复检 {record['复检编号']} 已受理，核销备件 {granted} 件",
            "reinspection": record,
        }
    return {
        "ok": False,
        "message": (
            f"可用备件不足（可用 {available} 件，需求 {qty} 件），"
            f"复检 {record['复检编号']} 已登记为待补齐"
        ),
        "reinspection": record,
    }


def list_reinspections(equip_inspect_id: int | None = None) -> list[dict[str, Any]]:
    rows = list(_reinspection_rows())
    if equip_inspect_id is not None:
        rows = [row for row in rows if int(row.get("equip_inspect_id", 0)) == equip_inspect_id]
    return sorted(rows, key=lambda row: int(row.get("id", 0)))


def resume_reinspection(reinspect_id: int) -> dict[str, Any]:
    """物资补齐后继续未完成的复检，重新核销签收依据。"""
    record = next(
        (row for row in _reinspection_rows() if int(row.get("id", 0)) == reinspect_id),
        None,
    )
    if record is None:
        return {"ok": False, "message": f"复检记录 {reinspect_id} 不存在"}
    if record.get("状态") == REINSPECT_DONE:
        return {"ok": False, "message": f"复检 {record['复检编号']} 已完成，无需继续"}

    remaining = int(record["需求数量"]) - int(record["已核销数量"])
    supply_id = int(record["supply_id"])
    with RECEIPT_LOCK:
        available = _available_qty(supply_id)
        if available < remaining:
            return {
                "ok": False,
                "message": f"可用备件仍不足（可用 {available} 件，尚需 {remaining} 件）",
                "reinspection": record,
            }
        allocations = _allocate_receipts(supply_id, remaining)
        record["已核销数量"] = int(record["已核销数量"]) + remaining
        record["核销明细"] = list(record.get("核销明细", [])) + allocations
        record["状态"] = REINSPECT_DONE
        record["完成时间"] = datetime.now().isoformat(timespec="seconds")
    return {
        "ok": True,
        "message": f"复检 {record['复检编号']} 已继续，补核销 {remaining} 件",
        "reinspection": record,
    }


def reinspection_basis(reinspect_id: int) -> dict[str, Any]:
    """已获受理的复检回查签收依据：核销明细引用的签收单（含已冲正记录）。"""
    record = next(
        (row for row in _reinspection_rows() if int(row.get("id", 0)) == reinspect_id),
        None,
    )
    if record is None:
        return {"ok": False, "message": f"复检记录 {reinspect_id} 不存在"}
    receipts: list[dict[str, Any]] = []
    for alloc in record.get("核销明细", []):
        receipt = next(
            (row for row in _receipt_rows() if row.get("回执编号") == alloc["回执编号"]),
            None,
        )
        if receipt is not None:
            receipts.append({**receipt, "本次核销数量": alloc["数量"]})
    return {"ok": True, "reinspection": record, "receipts": receipts}


def supply_pending_list() -> dict[str, Any]:
    """物资待处理清单：发货缺口、待补齐复检与已核销结果。"""
    applications: list[dict[str, Any]] = []
    for supply in store.rows("supply_chain"):
        if supply.get("status") != "已确认":
            continue
        sid = int(supply.get("id", 0))
        receipts = [row for row in _receipt_rows() if int(row.get("supply_id", 0)) == sid]
        effective = sum(
            int(row.get("实发数量", 0)) for row in receipts if row.get("状态") == RECEIPT_ACTIVE
        )
        consumed = sum(int(row.get("已核销数量", 0)) for row in receipts)
        try:
            applied = int(str(supply.get("申请数量", "0")))
        except ValueError:
            applied = 0
        applications.append({
            "supply_id": sid,
            "申请编号": supply.get("登记编号"),
            "物资名称": supply.get("物资名称"),
            "规格型号": supply.get("规格型号"),
            "申请数量": applied,
            "有效实发": effective,
            "已核销": consumed,
            "可用数量": effective - consumed,
            "待发缺口": max(applied - effective, 0),
        })

    pending = [row for row in _reinspection_rows() if row.get("状态") != REINSPECT_DONE]
    writeoffs: list[dict[str, Any]] = []
    for record in _reinspection_rows():
        for alloc in record.get("核销明细", []):
            writeoffs.append({
                "复检编号": record["复检编号"],
                "设备名称": record["设备名称"],
                "申请编号": record["申请编号"],
                "回执编号": alloc["回执编号"],
                "签收批次": alloc["签收批次"],
                "核销数量": alloc["数量"],
            })
    return {
        "applications": applications,
        "pending_reinspections": pending,
        "writeoffs": writeoffs,
        "pending_count": len(pending),
        "shortage_total": sum(item["待发缺口"] for item in applications),
    }


# ===========================================================================
# Business validation rules (independent validators)
# ===========================================================================

def validate_gas_threshold(values: dict[str, Any]) -> tuple[bool, str]:
    """校验瓦斯浓度阈值。"""
    gas_str = str(values.get("瓦斯浓度", "0")).replace("%", "")
    try:
        gas_val = float(gas_str)
    except ValueError:
        return False, "瓦斯浓度必须是数值"

    if gas_val >= GAS_EMERGENCY_THRESHOLD:
        return True, f"警报：瓦斯浓度 {gas_val}% 已达紧急停产阈值 {GAS_EMERGENCY_THRESHOLD}%"
    elif gas_val >= GAS_ALERT_THRESHOLD:
        return True, f"预警：瓦斯浓度 {gas_val}% 已达预警阈值 {GAS_ALERT_THRESHOLD}%"
    return True, "正常"


def check_license_expiry() -> list[dict[str, Any]]:
    """检查证照即将过期（30天以内）。"""
    expiring: list[dict[str, Any]] = []
    today = date.today()
    for row in store.rows("license_mgr"):
        if row.get("status") != "已确认":
            continue
        expiry_str = str(row.get("有效期至", ""))
        try:
            expiry = date.fromisoformat(expiry_str)
            days_left = (expiry - today).days
            if days_left <= LICENSE_EXPIRY_WARNING_DAYS:
                expiring.append({**row, "days_left": days_left})
        except ValueError:
            pass
    return expiring


def check_rectify_overdue() -> list[dict[str, Any]]:
    """检查逾期的隐患整改项。"""
    overdue: list[dict[str, Any]] = []
    today = date.today()
    for row in store.rows("hazard_rectify"):
        if row.get("status") in ("已撤回", "已确认"):
            continue
        deadline_str = str(row.get("整改期限", ""))
        try:
            deadline = date.fromisoformat(deadline_str)
            days_overdue = (today - deadline).days
            if days_overdue > RECTIFY_OVERDUE_DAYS:
                overdue.append({**row, "days_overdue": days_overdue})
        except ValueError:
            pass
    return overdue


def get_rectify_overview() -> dict[str, Any]:
    """隐患整改概览。"""
    rows = store.rows("hazard_rectify")
    drafted = sum(1 for r in rows if r.get("status") == "草稿")
    confirmed = sum(1 for r in rows if r.get("status") == "待确认")
    done = sum(1 for r in rows if r.get("status") == "已确认")
    overdue = check_rectify_overdue()
    return {
        "total": len(rows),
        "drafted": drafted,
        "in_progress": confirmed,
        "completed": done,
        "overdue": len(overdue),
    }


# ===========================================================================
# Dashboard / cross-module summary
# ===========================================================================

def cross_module_dashboard() -> dict[str, Any]:
    """跨模块综合看板。"""
    gas_alerts = check_gas_thresholds()
    expiring_licenses = check_license_expiry()
    overdue_rectify = check_rectify_overdue()
    closure_status = check_closure_prerequisites()

    return {
        "gas_alerts": len(gas_alerts),
        "gas_alert_details": [
            {"id": a["id"], "location": a.get("监测位置"), "level": a["alert_level"],
             "gas": a.get("gas_value"), "co": a.get("co_value")}
            for a in gas_alerts
        ],
        "expiring_licenses": len(expiring_licenses),
        "expiring_license_details": [
            {"id": l["id"], "type": l.get("证照类型"), "days_left": l.get("days_left")}
            for l in expiring_licenses
        ],
        "overdue_rectifications": len(overdue_rectify),
        "overdue_details": [
            {"id": r["id"], "desc": r.get("隐患描述"), "days_overdue": r.get("days_overdue")}
            for r in overdue_rectify
        ],
        "closure_ready": closure_status["can_close"],
        "closure_blockers": closure_status["blockers"],
    }


# ===========================================================================
# Persona / role access control
# ===========================================================================

PERSONA_MODULES = {
    "安监员": [
        "mine_register", "gas_monitor", "inspect_plan", "inspect_log",
        "hazard_rectify", "rectify_verify", "training_safe", "env_impact",
    ],
    "矿长": [
        "license_mgr", "emergency_plan", "drill_record", "foreman_shift",
        "accident_log", "supply_chain",
    ],
    "技术专家组": [
        "shaft_plan", "ventilation", "equip_inspect", "closure_audit",
    ],
}

PERSONA_DESC = {
    "安监员": "负责矿山登记、瓦斯监测、巡检计划与记录、隐患排查整改、安全培训和环境影响评估",
    "矿长": "负责证照管理、应急预案、演练记录、班前会管理、事故上报和物资供应审批",
    "技术专家组": "负责井巷设计审核、通风系统核定、设备检测和闭坑审查",
}


def persona_modules(persona: str) -> list[str]:
    """获取指定岗位可访问的模块列表。"""
    return PERSONA_MODULES.get(persona, [])


def check_persona_access(persona: str, module: str) -> bool:
    """检查指定岗位是否有准入规则访问某模块。"""
    return module in PERSONA_MODULES.get(persona, [])