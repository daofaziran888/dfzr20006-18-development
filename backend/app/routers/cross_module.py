"""跨模块业务流程API端点。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app import business_rules as br
from app.schemas import ActionResult, EntryPayload
from app.store import store

router = APIRouter(prefix="/api/cross", tags=["跨模块流程"])


# ---- Flow 1: 矿山登记 → 证照管理 → 井巷设计 ----

@router.get("/mine-to-license/{mine_id}")
def mine_to_license(mine_id: int) -> dict:
    """检查矿山登记状态以供证照审批。"""
    return br.flow_mine_to_license(mine_id)


@router.get("/license-to-shaft/{mine_id}")
def license_to_shaft(mine_id: int) -> dict:
    """检查井巷设计前置条件（矿山确认+有效证照）。"""
    return br.flow_license_to_shaft(mine_id)


# ---- Flow 2: 井巷设计 → 通风系统 → 瓦斯监测 ----

@router.get("/shaft-to-ventilation/{shaft_id}")
def shaft_to_ventilation(shaft_id: int) -> dict:
    return br.flow_shaft_to_ventilation(shaft_id)


@router.get("/ventilation-to-gas/{vent_id}")
def ventilation_to_gas(vent_id: int) -> dict:
    return br.flow_ventilation_to_gas(vent_id)


# ---- Flow 3: 瓦斯监测 → 巡检计划 → 巡检记录 ----

@router.get("/gas-thresholds")
def gas_thresholds() -> dict:
    """获取所有超阈值的瓦斯监测记录。"""
    alerts = br.check_gas_thresholds()
    return {"count": len(alerts), "alerts": alerts}


@router.post("/gas-trigger-inspect/{gas_id}")
def gas_trigger_inspect(gas_id: int) -> dict:
    """瓦斯超阈值时自动生成巡检计划。"""
    return br.gas_trigger_inspect_plan(gas_id)


# ---- Flow 4: 巡检记录 → 隐患整改 ----

@router.post("/inspect-to-hazard/{log_id}")
def inspect_to_hazard(log_id: int) -> dict:
    """巡检不合格时自动生成隐患整改记录。"""
    return br.inspect_log_to_hazard(log_id)


# ---- Flow 5: 隐患整改 → 整改验收 ----

@router.get("/hazard-verify/{hazard_id}")
def hazard_verify(hazard_id: int) -> dict:
    """检查整改验收条件。"""
    return br.verify_hazard_rectify(hazard_id)


# ---- Flow 6: 应急预案 → 演练记录 → 安全培训 ----

@router.get("/plan-to-drill/{plan_id}")
def plan_to_drill(plan_id: int) -> dict:
    return br.flow_plan_to_drill(plan_id)


@router.get("/drill-to-training/{drill_id}")
def drill_to_training(drill_id: int) -> dict:
    return br.drill_to_training(drill_id)


# ---- Flow 7: 设备检测 → 物资供应 ----

@router.post("/equip-to-supply/{inspect_id}")
def equip_to_supply(inspect_id: int) -> dict:
    """设备检测不合格时自动生成物资供应申请。"""
    return br.equip_inspect_to_supply(inspect_id)


# ---- Flow 8: 事故上报 → 隐患整改 → 闭坑审查 ----

@router.post("/accident-to-hazard/{accident_id}")
def accident_to_hazard(accident_id: int) -> dict:
    """事故上报后自动创建隐患整改。"""
    return br.accident_to_hazard(accident_id)


@router.get("/closure-prerequisites")
def closure_prerequisites() -> dict:
    """闭坑审查前置条件检查。"""
    return br.check_closure_prerequisites()


# ---- Flow 9: 环境影响 → 闭坑审查 ----

@router.get("/env-for-closure/{mine_id}")
def env_for_closure(mine_id: int) -> dict:
    """获取指定矿山环评数据供闭坑审查。"""
    return br.env_for_closure(mine_id)


# ---- Flow 10: 班前会管理 → 巡检计划 ----

@router.post("/foreman-to-inspect/{foreman_id}")
def foreman_to_inspect(foreman_id: int) -> dict:
    """根据班前会出勤自动分配巡检任务。"""
    return br.foreman_to_inspect(foreman_id)


# ---- Flow 11: 物资供应 → 备件签收 → 设备复检 ----

@router.post("/supply-receipts/import")
def supply_receipt_import(payload: EntryPayload) -> dict:
    """仓管导入备件签收单（原始或更正），回传实发件数与签收批次。"""
    return br.import_supply_receipt(payload.values)


@router.get("/supply-receipts")
def supply_receipt_list(
    supply_code: str | None = Query(default=None, alias="申请编号"),
    batch: str | None = Query(default=None, alias="签收批次"),
    receipt_no: str | None = Query(default=None, alias="回执编号"),
    status: str | None = Query(default=None, alias="状态"),
) -> dict:
    """按实际回执查询签收记录，原文件与补录记录都能查到。"""
    items = br.list_supply_receipts(
        supply_code=supply_code, batch=batch, receipt_no=receipt_no, status=status)
    return {"items": items, "total": len(items)}


@router.get("/supply-receipts/basis")
def supply_receipt_basis(supply_id: int | None = Query(default=None)) -> dict:
    """复检备件签收依据：按申请与签收批次汇总有效实发、已核销与可用。"""
    items = br.supply_receipt_basis(supply_id)
    return {"items": items, "total": len(items)}


@router.get("/supply-pending-list")
def supply_pending_list() -> dict:
    """物资待处理清单：发货缺口、待补齐复检与核销结果。"""
    return br.supply_pending_list()


@router.post("/equip-reinspect")
def equip_reinspect(payload: EntryPayload) -> dict:
    """设备检测提交复检，核销复检备件签收依据。"""
    return br.submit_reinspection(payload.values)


@router.get("/equip-reinspect")
def equip_reinspect_list(equip_inspect_id: int | None = Query(default=None)) -> dict:
    """复检记录列表，可按检测记录过滤。"""
    items = br.list_reinspections(equip_inspect_id)
    return {"items": items, "total": len(items)}


@router.post("/equip-reinspect/{reinspect_id}/resume")
def equip_reinspect_resume(reinspect_id: int) -> dict:
    """物资补齐后继续未完成的复检。"""
    return br.resume_reinspection(reinspect_id)


@router.get("/equip-reinspect/{reinspect_id}/basis")
def equip_reinspect_basis(reinspect_id: int) -> dict:
    """已获受理的设备回查签收依据（含已冲正的原文件）。"""
    return br.reinspection_basis(reinspect_id)


# ---- Business rules ----

@router.get("/license-expiry")
def license_expiry() -> dict:
    """检查即将过期的证照。"""
    expiring = br.check_license_expiry()
    return {"count": len(expiring), "expiring": expiring}


@router.get("/rectify-overdue")
def rectify_overdue() -> dict:
    """检查逾期的隐患整改项。"""
    return {"overdue": br.check_rectify_overdue()}


@router.get("/rectify-overview")
def rectify_overview() -> dict:
    """隐患整改概览。"""
    return br.get_rectify_overview()


# ---- Dashboard ----

@router.get("/dashboard")
def cross_dashboard() -> dict:
    """跨模块综合看板。"""
    return br.cross_module_dashboard()


# ---- Persona ----

@router.get("/persona-modules")
def persona_modules(persona: str = Query(..., description="安监员|矿长|技术专家组")):
    modules = br.persona_modules(persona)
    return {
        "persona": persona,
        "desc": br.PERSONA_DESC.get(persona, ""),
        "modules": modules,
        "count": len(modules),
    }


@router.get("/persona-check")
def persona_check(persona: str = Query(...), module: str = Query(...)):
    has_access = br.check_persona_access(persona, module)
    return {"persona": persona, "module": module, "access": has_access}


# ---- Snapshot ----

@router.get("/all-snapshots")
def all_snapshots() -> dict:
    """获取所有模块的领域快照。"""
    from app.services import SERVICES
    return {name: svc.domain_snapshot() for name, svc in SERVICES.items()}