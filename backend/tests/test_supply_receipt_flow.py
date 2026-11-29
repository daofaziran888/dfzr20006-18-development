"""备件签收与设备复检核销流程测试。

覆盖用户剧本：已审批申请导入签收单（原始/更正）、按有效结论计实发、
复检并发核销只受理一笔、核销落到物资待处理清单、补齐后继续、
以及交错场景下原文件仍可回查。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

# 确保 backend 目录在 python path 中
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "backend"))

import pytest
from fastapi.testclient import TestClient

from app import business_rules as br
from app.main import app
from app.store import store


def _reload_store():
    """重新加载种子数据并清空辅助表（各测试间独立）。"""
    import importlib
    import app.seed
    importlib.reload(app.seed)
    store._tables = {
        name: [dict(row) for row in rows]
        for name, rows in app.seed.SEED_ROWS.items()
    }
    store.reset_aux()
    return store


def _approve_supply2():
    """把 SUPP-0002（防爆轴流风机，申请 2 件）审批通过。"""
    supply = store.find("supply_chain", 2)
    supply["status"] = "已确认"
    supply["pending"] = False
    return supply


def _import(qty: int, kind: str = "原始", batch: str = "BATCH-01", **overrides):
    values = {
        "申请编号": "SUPP-0002",
        "规格型号": "FBD-No7.1/2x37",
        "签收批次": batch,
        "实发数量": qty,
        "附件名称": f"{batch}.pdf",
        "记录类型": kind,
    }
    values.update(overrides)
    return br.import_supply_receipt(values)


# ===========================================================================
# 签收导入匹配校验
# ===========================================================================

class TestReceiptImportMatching:
    """导入必须匹配物资申请编号、规格和签收批次。"""

    def test_import_unknown_application_rejected(self):
        _reload_store()
        result = _import(1, 申请编号="SUPP-9999")
        assert result["ok"] is False
        assert "匹配物资申请编号" in result["message"]

    def test_import_unapproved_application_rejected(self):
        """未审批（待确认）的申请不能导入签收单。"""
        _reload_store()
        # SUPP-0002 种子状态为待确认
        result = _import(1)
        assert result["ok"] is False
        assert "尚未审批" in result["message"]

    def test_import_spec_mismatch_rejected(self):
        _reload_store()
        _approve_supply2()
        result = _import(1, 规格型号="FBD-No8.0/2x55")
        assert result["ok"] is False
        assert "不一致" in result["message"]

    def test_import_non_positive_qty_rejected(self):
        _reload_store()
        _approve_supply2()
        assert _import(0)["ok"] is False
        assert _import(-1)["ok"] is False
        assert _import("abc")["ok"] is False  # type: ignore[arg-type]

    def test_import_missing_required_fields(self):
        _reload_store()
        _approve_supply2()
        result = br.import_supply_receipt({"申请编号": "SUPP-0002", "实发数量": 1})
        assert result["ok"] is False
        assert "必填" in result["message"]

    def test_import_success_issues_receipt(self):
        """原始导入成功，出具回执编号与有效实发。"""
        _reload_store()
        _approve_supply2()
        result = _import(1)
        assert result["ok"] is True
        receipt = result["receipt"]
        assert receipt["回执编号"] == "RCPT-0001"
        assert receipt["状态"] == "有效"
        assert receipt["记录类型"] == "原始"
        assert result["批次有效实发"] == 1
        assert result["申请可用数量"] == 1

    def test_duplicate_original_batch_rejected(self):
        """同一签收批次已有有效签收单时，原始导入被拒绝并提示更正。"""
        _reload_store()
        _approve_supply2()
        assert _import(1)["ok"] is True
        result = _import(1)
        assert result["ok"] is False
        assert "更正" in result["message"]

    def test_correction_without_original_rejected(self):
        _reload_store()
        _approve_supply2()
        result = _import(2, kind="更正")
        assert result["ok"] is False
        assert "没有可更正" in result["message"]

    def test_invalid_record_type_rejected(self):
        _reload_store()
        _approve_supply2()
        result = _import(1, kind="补录x")
        assert result["ok"] is False
        assert "原始" in result["message"]


# ===========================================================================
# 更正冲正：按有效结论计实发
# ===========================================================================

class TestReceiptCorrection:
    """同一签收批次冲正时按有效结论计实发，不得把旧记录与更正叠加。"""

    def test_correction_supersedes_original(self):
        _reload_store()
        _approve_supply2()
        first = _import(1)["receipt"]
        result = _import(2, kind="更正", 附件名称="更正件.pdf")
        assert result["ok"] is True
        assert result["superseded"] == [first["回执编号"]]
        # 旧记录已冲正，新记录有效
        rows = br.list_supply_receipts(supply_code="SUPP-0002")
        assert len(rows) == 2
        old, new = rows
        assert old["状态"] == "已冲正"
        assert new["状态"] == "有效"
        assert new["记录类型"] == "更正"

    def test_effective_qty_not_stacked(self):
        """1 件旧记录 + 2 件更正 = 有效实发 2 件，而不是 3 件。"""
        _reload_store()
        _approve_supply2()
        _import(1)
        _import(2, kind="更正")
        basis = br.supply_receipt_basis(2)[0]
        assert basis["有效实发"] == 2
        assert basis["可用数量"] == 2

    def test_correction_can_reduce_qty(self):
        _reload_store()
        _approve_supply2()
        _import(2)
        _import(1, kind="更正")
        basis = br.supply_receipt_basis(2)[0]
        assert basis["有效实发"] == 1

    def test_query_by_receipt_no_finds_original_and_correction(self):
        """原文件与补录记录都能按实际回执查到。"""
        _reload_store()
        _approve_supply2()
        rcpt1 = _import(1)["receipt"]["回执编号"]
        rcpt2 = _import(2, kind="更正")["receipt"]["回执编号"]
        original = br.list_supply_receipts(receipt_no=rcpt1)
        correction = br.list_supply_receipts(receipt_no=rcpt2)
        assert len(original) == 1 and original[0]["状态"] == "已冲正"
        assert len(correction) == 1 and correction[0]["状态"] == "有效"

    def test_query_by_batch_returns_all_records(self):
        _reload_store()
        _approve_supply2()
        _import(1)
        _import(2, kind="更正")
        rows = br.list_supply_receipts(supply_code="SUPP-0002", batch="BATCH-01")
        assert len(rows) == 2

    def test_second_correction_supersedes_first(self):
        _reload_store()
        _approve_supply2()
        _import(1)
        _import(2, kind="更正")
        result = _import(2, kind="更正")
        assert result["ok"] is True
        rows = br.list_supply_receipts(supply_code="SUPP-0002")
        active = [row for row in rows if row["状态"] == "有效"]
        assert len(active) == 1
        assert len(rows) == 3


# ===========================================================================
# 复检核销
# ===========================================================================

class TestReinspectionWriteoff:
    """设备检测办理复检时核销复检备件签收依据。"""

    def test_writeoff_consumes_available(self):
        _reload_store()
        _approve_supply2()
        _import(2)
        result = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        assert result["ok"] is True
        record = result["reinspection"]
        assert record["状态"] == "已完成"
        assert record["已核销数量"] == 1
        assert record["核销明细"][0]["回执编号"] == "RCPT-0001"
        assert br.supply_receipt_basis(2)[0]["可用数量"] == 1

    def test_writeoff_insufficient_goes_pending(self):
        """可用不足时复检登记为待补齐，落到物资待处理清单。"""
        _reload_store()
        _approve_supply2()
        _import(1)
        result = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 2})
        assert result["ok"] is False
        assert result["reinspection"]["状态"] == "待补齐"
        pending = br.supply_pending_list()
        assert pending["pending_count"] == 1
        assert pending["pending_reinspections"][0]["复检编号"] == result["reinspection"]["复检编号"]

    def test_resume_after_replenishment(self):
        """补齐后未完成的复检可以继续。"""
        _reload_store()
        _approve_supply2()
        _import(1)
        submitted = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 2})
        rid = submitted["reinspection"]["id"]
        # 未补齐前继续失败
        blocked = br.resume_reinspection(rid)
        assert blocked["ok"] is False
        assert "仍不足" in blocked["message"]
        # 仓管补录第二批 1 件后继续成功
        _import(1, batch="BATCH-02")
        resumed = br.resume_reinspection(rid)
        assert resumed["ok"] is True
        assert resumed["reinspection"]["状态"] == "已完成"
        assert resumed["reinspection"]["已核销数量"] == 2
        # 核销明细覆盖两个批次
        batches = {item["签收批次"] for item in resumed["reinspection"]["核销明细"]}
        assert batches == {"BATCH-01", "BATCH-02"}

    def test_resume_completed_rejected(self):
        _reload_store()
        _approve_supply2()
        _import(1)
        done = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        result = br.resume_reinspection(done["reinspection"]["id"])
        assert result["ok"] is False
        assert "无需继续" in result["message"]

    def test_reinspect_requires_approved_supply(self):
        _reload_store()
        # SUPP-0002 未审批
        result = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        assert result["ok"] is False
        assert "尚未审批" in result["message"]

    def test_reinspect_unknown_equip_rejected(self):
        _reload_store()
        _approve_supply2()
        result = br.submit_reinspection(
            {"equip_inspect_id": 999, "supply_id": 2, "需求数量": 1})
        assert result["ok"] is False
        assert "不存在" in result["message"]

    def test_accepted_equipment_can_trace_basis(self):
        """已获受理的设备可回查签收依据。"""
        _reload_store()
        _approve_supply2()
        _import(1)
        done = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        basis = br.reinspection_basis(done["reinspection"]["id"])
        assert basis["ok"] is True
        assert basis["receipts"][0]["回执编号"] == "RCPT-0001"
        assert basis["receipts"][0]["本次核销数量"] == 1


# ===========================================================================
# 并发核销：同一件备品只受理一笔
# ===========================================================================

class TestConcurrentWriteoff:
    """两笔复检并发核销同一件备品时只能受理一笔。"""

    def test_concurrent_writeoff_only_one_accepted(self):
        _reload_store()
        _approve_supply2()
        _import(1)  # 只有 1 件可用
        results = []
        barrier = threading.Barrier(2)

        def submit(equip_id):
            barrier.wait()
            results.append(br.submit_reinspection(
                {"equip_inspect_id": equip_id, "supply_id": 2, "需求数量": 1}))

        threads = [threading.Thread(target=submit, args=(eid,)) for eid in (2, 3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        accepted = [r for r in results if r["ok"]]
        pending = [r for r in results if not r["ok"]]
        assert len(accepted) == 1, "同一件备品只能受理一笔复检"
        assert len(pending) == 1
        assert accepted[0]["reinspection"]["状态"] == "已完成"
        assert pending[0]["reinspection"]["状态"] == "待补齐"
        # 核销总量不超过实发
        assert br.supply_receipt_basis(2)[0]["已核销"] == 1

    def test_concurrent_writeoff_with_enough_stock(self):
        _reload_store()
        _approve_supply2()
        _import(2)  # 2 件可用，两笔都应受理
        results = []
        barrier = threading.Barrier(2)

        def submit(equip_id):
            barrier.wait()
            results.append(br.submit_reinspection(
                {"equip_inspect_id": equip_id, "supply_id": 2, "需求数量": 1}))

        threads = [threading.Thread(target=submit, args=(eid,)) for eid in (2, 3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert all(r["ok"] for r in results)
        assert br.supply_receipt_basis(2)[0]["可用数量"] == 0


# ===========================================================================
# 交错场景：第一次复检提交与更正附件导入交错
# ===========================================================================

class TestInterleavedScenario:
    """申请 2 件 → 签收 1 件 → 设备A复检 → 更正为 2 件 → 设备B复检。"""

    def test_full_interleaved_flow(self):
        _reload_store()
        _approve_supply2()

        # 仓管先上传实发 1 件的签收单
        first = _import(1)
        assert first["ok"] is True
        rcpt1 = first["receipt"]["回执编号"]

        # 值班员在设备A旁提交复检，核销 1 件
        equip_a = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        assert equip_a["ok"] is True

        # 更正附件随后到达：同一批签收改成实发 2 件
        corrected = _import(2, kind="更正", 附件名称="签收单-更正.pdf")
        assert corrected["ok"] is True
        assert corrected["superseded"] == [rcpt1]
        # 冲正后可用 = 有效 2 − 已核销 1 = 1，不是 1+2−1
        assert corrected["申请可用数量"] == 1

        # 值班员在设备B旁提交复检
        equip_b = br.submit_reinspection(
            {"equip_inspect_id": 3, "supply_id": 2, "需求数量": 1})
        assert equip_b["ok"] is True

        # 核对两台设备：都能完成，实际采用 2 件
        assert equip_a["reinspection"]["状态"] == "已完成"
        assert equip_b["reinspection"]["状态"] == "已完成"
        basis = br.supply_receipt_basis(2)[0]
        assert basis["有效实发"] == 2
        assert basis["已核销"] == 2
        assert basis["可用数量"] == 0

        # 重新打开签收页仍可回查最早一件的依据
        original = br.list_supply_receipts(receipt_no=rcpt1)
        assert len(original) == 1
        assert original[0]["状态"] == "已冲正"
        assert original[0]["实发数量"] == 1
        # 设备A的核销依据指向最早那张回执
        trace = br.reinspection_basis(equip_a["reinspection"]["id"])
        assert trace["receipts"][0]["回执编号"] == rcpt1
        assert trace["receipts"][0]["状态"] == "已冲正"

    def test_correction_before_first_reinspect(self):
        """更正先到时，两台设备复检都能直接完成。"""
        _reload_store()
        _approve_supply2()
        _import(1)
        _import(2, kind="更正")
        equip_a = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        equip_b = br.submit_reinspection(
            {"equip_inspect_id": 3, "supply_id": 2, "需求数量": 1})
        assert equip_a["ok"] is True
        assert equip_b["ok"] is True
        assert br.supply_receipt_basis(2)[0]["已核销"] == 2

    def test_second_device_waits_until_correction(self):
        """更正未到时第二台设备待补齐，更正到达后继续完成。"""
        _reload_store()
        _approve_supply2()
        _import(1)
        equip_a = br.submit_reinspection(
            {"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        assert equip_a["ok"] is True
        # 设备B提交时可用为 0 → 待补齐
        equip_b = br.submit_reinspection(
            {"equip_inspect_id": 3, "supply_id": 2, "需求数量": 1})
        assert equip_b["ok"] is False
        assert equip_b["reinspection"]["状态"] == "待补齐"
        # 更正到达（实发 2 件）后继续
        _import(2, kind="更正")
        resumed = br.resume_reinspection(equip_b["reinspection"]["id"])
        assert resumed["ok"] is True
        assert resumed["reinspection"]["状态"] == "已完成"
        # 总核销仍是 2 件
        assert br.supply_receipt_basis(2)[0]["已核销"] == 2


# ===========================================================================
# 物资待处理清单
# ===========================================================================

class TestSupplyPendingList:
    """核销结果落到物资待处理清单。"""

    def test_pending_list_shows_shortage(self):
        _reload_store()
        _approve_supply2()
        _import(1)  # 申请 2 件只实发 1 件
        pending = br.supply_pending_list()
        app_row = next(a for a in pending["applications"] if a["申请编号"] == "SUPP-0002")
        assert app_row["申请数量"] == 2
        assert app_row["有效实发"] == 1
        assert app_row["待发缺口"] == 1
        assert pending["shortage_total"] >= 1

    def test_pending_list_tracks_writeoffs(self):
        _reload_store()
        _approve_supply2()
        _import(2)
        br.submit_reinspection({"equip_inspect_id": 2, "supply_id": 2, "需求数量": 1})
        pending = br.supply_pending_list()
        assert len(pending["writeoffs"]) == 1
        writeoff = pending["writeoffs"][0]
        assert writeoff["设备名称"] == "液压支架ZY10000/28/62"
        assert writeoff["回执编号"] == "RCPT-0001"
        assert writeoff["核销数量"] == 1
        assert pending["pending_count"] == 0

    def test_pending_list_excludes_unapproved_applications(self):
        _reload_store()
        pending = br.supply_pending_list()
        codes = {a["申请编号"] for a in pending["applications"]}
        assert "SUPP-0001" in codes      # 已确认
        assert "SUPP-0002" not in codes  # 待确认
        assert "SUPP-0003" not in codes  # 草稿


# ===========================================================================
# API 端点
# ===========================================================================

class TestReceiptApiEndpoints:
    """签收与复检 API 端点。"""

    def setup_method(self):
        _reload_store()
        self.client = TestClient(app)
        resp = self.client.post("/api/supply_chain/2/actions", json={"action": "审批物资"})
        assert resp.json()["ok"] is True

    def test_import_endpoint(self):
        resp = self.client.post("/api/cross/supply-receipts/import", json={"values": {
            "申请编号": "SUPP-0002", "规格型号": "FBD-No7.1/2x37",
            "签收批次": "BATCH-01", "实发数量": 1,
        }})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["receipt"]["回执编号"] == "RCPT-0001"

    def test_list_endpoint_filters(self):
        self.client.post("/api/cross/supply-receipts/import", json={"values": {
            "申请编号": "SUPP-0002", "规格型号": "FBD-No7.1/2x37",
            "签收批次": "BATCH-01", "实发数量": 1,
        }})
        self.client.post("/api/cross/supply-receipts/import", json={"values": {
            "申请编号": "SUPP-0002", "规格型号": "FBD-No7.1/2x37",
            "签收批次": "BATCH-01", "实发数量": 2, "记录类型": "更正",
        }})
        resp = self.client.get("/api/cross/supply-receipts", params={"申请编号": "SUPP-0002"})
        assert resp.json()["total"] == 2
        resp = self.client.get("/api/cross/supply-receipts", params={"回执编号": "RCPT-0001"})
        items = resp.json()["items"]
        assert len(items) == 1 and items[0]["状态"] == "已冲正"
        resp = self.client.get("/api/cross/supply-receipts", params={"状态": "有效"})
        assert resp.json()["total"] == 1

    def test_basis_endpoint(self):
        self.client.post("/api/cross/supply-receipts/import", json={"values": {
            "申请编号": "SUPP-0002", "规格型号": "FBD-No7.1/2x37",
            "签收批次": "BATCH-01", "实发数量": 2,
        }})
        resp = self.client.get("/api/cross/supply-receipts/basis", params={"supply_id": 2})
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["可用数量"] == 2
        assert data["items"][0]["批次"][0]["签收批次"] == "BATCH-01"

    def test_reinspect_and_resume_endpoints(self):
        self.client.post("/api/cross/supply-receipts/import", json={"values": {
            "申请编号": "SUPP-0002", "规格型号": "FBD-No7.1/2x37",
            "签收批次": "BATCH-01", "实发数量": 1,
        }})
        # 需求 2 件 → 待补齐
        resp = self.client.post("/api/cross/equip-reinspect", json={"values": {
            "equip_inspect_id": 2, "supply_id": 2, "需求数量": 2,
        }})
        data = resp.json()
        assert data["ok"] is False
        rid = data["reinspection"]["id"]
        # 补录第二批后继续
        self.client.post("/api/cross/supply-receipts/import", json={"values": {
            "申请编号": "SUPP-0002", "规格型号": "FBD-No7.1/2x37",
            "签收批次": "BATCH-02", "实发数量": 1,
        }})
        resp = self.client.post(f"/api/cross/equip-reinspect/{rid}/resume")
        assert resp.json()["ok"] is True
        # 复检列表与依据回查
        resp = self.client.get("/api/cross/equip-reinspect", params={"equip_inspect_id": 2})
        assert resp.json()["total"] == 1
        resp = self.client.get(f"/api/cross/equip-reinspect/{rid}/basis")
        assert resp.json()["ok"] is True
        assert len(resp.json()["receipts"]) == 2

    def test_pending_list_endpoint(self):
        self.client.post("/api/cross/supply-receipts/import", json={"values": {
            "申请编号": "SUPP-0002", "规格型号": "FBD-No7.1/2x37",
            "签收批次": "BATCH-01", "实发数量": 1,
        }})
        resp = self.client.get("/api/cross/supply-pending-list")
        data = resp.json()
        assert "applications" in data
        assert "pending_reinspections" in data
        assert "writeoffs" in data

    def test_health_still_18_modules(self):
        resp = self.client.get("/api/health")
        assert resp.json()["modules"] == 18
