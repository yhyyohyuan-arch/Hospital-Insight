"""Unit & API tests for Qwen smart data import auto-routing and semantic column mapping."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.data_processing import qwen_router_service  # noqa: E402


def _make_nonstandard_ops_xlsx() -> bytes:
    df = pd.DataFrame(
        [
            {
                "日期": "2026-03-01",
                "临床科室名称": "外二科（泌尿外科）",
                "门急诊量": 45,
                "出院人次": 6,
                "手术量": 3,
                "开放床日": 40,
                "占用床日": 34,
                "总营收": 52000.0,
                "总支出": 41000.0,
                "卫材费用": 8800.0,
            }
        ]
    )
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()


def test_qwen_smart_router_semantic_mapping_and_hallucination_guard(monkeypatch):
    monkeypatch.setattr(settings, "QWEN_API_KEY", "test_key_only")
    monkeypatch.setattr(settings, "QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    monkeypatch.setattr(settings, "QWEN_MODEL", "qwen-plus")

    fake_qwen_json = {
        "import_type": "ops",
        "confidence": 0.96,
        "reason": "包含日期、临床科室名称、门急诊量、总营收等经营日报汇总指标",
        "column_mapping": {
            "record_date": "日期",
            "department": "临床科室名称",
            "outpatient_visits": "门急诊量",
            "discharges": "出院人次",
            "surgeries": "手术量",
            "open_bed_days": "开放床日",
            "occupied_bed_days": "占用床日",
            "medical_revenue": "总营收",
            "medical_expense": "总支出",
            "consumables_expense": "卫材费用",
            "fake_field": "不存在的列",  # must be stripped
            "drg_code": "门急诊量",  # not allowed in ops, must be stripped
        },
    }

    class DummyResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(fake_qwen_json, ensure_ascii=False)}}]}

    class DummyClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return DummyResp()

    monkeypatch.setattr(qwen_router_service.httpx, "Client", DummyClient)

    res = qwen_router_service.smart_inspect_upload_file(_make_nonstandard_ops_xlsx(), "三月经营表.xlsx", "auto")
    assert res["import_type"] == "ops"
    assert res["routed_by"] == "qwen"
    assert res["routing_confidence"] == 0.96
    assert res["target_label"] == "经营日报"
    assert res["auto_mapping"]["outpatient_visits"] == "门急诊量"
    assert res["auto_mapping"]["medical_revenue"] == "总营收"
    assert "fake_field" not in res["auto_mapping"]
    assert "drg_code" not in res["auto_mapping"]


def test_qwen_smart_router_rule_fallback_and_api_auto_inspect(monkeypatch):
    monkeypatch.setattr(settings, "QWEN_API_KEY", "")
    with TestClient(app) as client:
        tok = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@2026"}).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}

        r_st = client.get("/api/v1/data-center/qwen-status", headers=h)
        assert r_st.status_code == 200 and r_st.json()["configured"] is False

        r_ins = client.post(
            "/api/v1/data-center/upload/inspect",
            headers=h,
            data={"import_type": "auto"},
            files={"file": ("运营日报_测试.xlsx", _make_nonstandard_ops_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert r_ins.status_code == 200, r_ins.text
        body = r_ins.json()
        assert body["import_type"] == "ops"
        assert body["routed_by"] == "rule_fallback"
        assert body["target_route"] == "/departments"


def _make_multisheet_hospital_workbook(dept_name: str = "全新测试心血管科") -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "01_医院年度总览"
    ws0.append(["清河市第二人民医院 2023-2025 年度总览"])
    ws0.append(["单位：万元 / 人次"])
    ws0.append(["指标名称", "2023年", "2024年", "2025年"])
    ws0.append(["总收入(万元)", 21000, 23000, 25000])

    ws1 = wb.create_sheet("02_月度运营趋势(36个月)")
    ws1.append(["清河市第二人民医院 月度运营趋势"])
    ws1.append(["说明：含门急诊与住院"])
    ws1.append(["年月", "门急诊人次", "出院人次", "住院手术台次", "总收入(万元)", "总支出(万元)"])
    ws1.append(["2025-11", 32000, 2400, 680, 2100.5, 1950.2])
    ws1.append(["2025-12", 34500, 2600, 720, 2250.0, 2080.0])
    ws1.append(["合计", 66500, 5000, 1400, 4350.5, 4030.2])

    ws2 = wb.create_sheet("06_住院病例明细(病案首页)")
    ws2.append(["住院病例明细表"])
    ws2.append(["脱敏数据"])
    ws2.append([
        "病案号", "出院科室", "性别", "年龄", "参保类型", "入院日期", "出院日期",
        "住院天数", "主诊断ICD10", "主要诊断名称", "DRG编码", "DRG组名称", "RW权重",
        "住院总费用", "药品费", "卫生材料费", "检查检验费", "DRG支付标准", "单病例DRG盈亏",
    ])
    ws2.append([
        "QH20250001", dept_name, "男", 62, "职工医保", "2025-12-01", "2025-12-08",
        7, "I25.1", "冠心病", "FM19", "经皮冠状动脉支架植入", 2.15,
        18000.0, 3600.0, 7200.0, 1800.0, 19500.0, 1500.0,
    ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_multisheet_banner_workbook_auto_route_and_commit(monkeypatch):
    import uuid
    from app.core.database import SessionLocal
    from app.models.tables import DailyOperationalRecord, DataBatch, Department, DrgCase
    from app.modules.drg_intelligence.models import (
        DrgIntelCase,
        DrgIntelCaseGrouping,
        DrgIntelClinicalProfile,
        DrgIntelGroup,
        DrgIntelSettlement,
    )

    monkeypatch.setattr(settings, "QWEN_API_KEY", "")
    test_dept_name = f"全新测试心血管科_{uuid.uuid4().hex[:6]}"
    wb_bytes = _make_multisheet_hospital_workbook(test_dept_name)
    created_batch_ids: list[int] = []
    try:
        with TestClient(app) as client:
            tok = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@2026"}).json()["access_token"]
            h = {"Authorization": f"Bearer {tok}"}

            r_ins = client.post(
                "/api/v1/data-center/upload/inspect",
                headers=h,
                data={"import_type": "auto"},
                files={"file": ("全维度运营数据.xlsx", wb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert r_ins.status_code == 200, r_ins.text
            ins = r_ins.json()
            plans = ins["sheet_plans"]
            assert len(plans) == 2, plans
            by_type = {p["import_type"]: p for p in plans}
            assert "ops" in by_type and "drg" in by_type
            assert by_type["ops"]["sheet_name"] == "02_月度运营趋势(36个月)"
            assert by_type["ops"]["total_rows"] == 2  # footer 合计 stripped
            assert by_type["drg"]["sheet_name"] == "06_住院病例明细(病案首页)"

            # Commit both sheets
            for plan in plans:
                r_com = client.post(
                    "/api/v1/data-center/upload/commit",
                    headers=h,
                    data={
                        "import_type": plan["import_type"],
                        "column_mapping_json": json.dumps(plan["auto_mapping"], ensure_ascii=False),
                        "sheet_name": plan["sheet_name"],
                    },
                    files={"file": ("全维度运营数据.xlsx", wb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                )
                assert r_com.status_code == 200, r_com.text
                com = r_com.json()
                created_batch_ids.append(com["batch_id"])
                assert com["inserted_rows"] == plan["total_rows"]
                if plan["import_type"] == "drg":
                    assert com["created_departments"] >= 1

            # Verify newly added batch delete API cleanly removes each imported batch
            for bid in list(created_batch_ids):
                r_del = client.delete(f"/api/v1/data-center/batches/{bid}", headers=h)
                assert r_del.status_code == 200, r_del.text
                assert r_del.json()["deleted"] is True
                created_batch_ids.remove(bid)
    finally:
        # Clean up test-inserted rows in FK-safe order so downstream seeded-count tests remain isolated
        from app.models.tables import DataQualityRecord

        db = SessionLocal()
        try:
            ic = db.query(DrgIntelCase).filter(DrgIntelCase.case_no == "QH20250001").first()
            if ic:
                db.query(DrgIntelCaseGrouping).filter(DrgIntelCaseGrouping.case_id == ic.id).delete()
                db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id == ic.id).delete()
                db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id == ic.id).delete()
                db.delete(ic)
                db.flush()
            db.query(DrgIntelGroup).filter(DrgIntelGroup.drg_code == "FM19").delete()
            if created_batch_ids:
                db.query(DataQualityRecord).filter(DataQualityRecord.batch_id.in_(created_batch_ids)).delete(synchronize_session=False)
                db.query(DailyOperationalRecord).filter(DailyOperationalRecord.batch_id.in_(created_batch_ids)).delete(synchronize_session=False)
                db.query(DrgCase).filter(DrgCase.batch_id.in_(created_batch_ids)).delete(synchronize_session=False)
                db.flush()
                db.query(DataBatch).filter(DataBatch.id.in_(created_batch_ids)).delete(synchronize_session=False)
            db.flush()
            db.query(Department).filter(Department.name.in_([test_dept_name, "全院汇总"])).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()
