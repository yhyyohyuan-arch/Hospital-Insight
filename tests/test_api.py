import io
import json
import shutil
import sys
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_health_endpoint(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["database_connected"] is True
    assert body["recommendations_enabled"] is False


def test_auth_and_rbac_isolation(client: TestClient):
    # Invalid password must fail
    bad = client.post("/api/v1/auth/login", json={"username": "dean", "password": "wrong"})
    assert bad.status_code == 401

    # Unauthenticated request must fail
    assert client.get("/api/v1/dashboard/overview").status_code == 401

    # Dean cannot access user management
    dean_token = _login(client, "dean", "Dean@2026")
    assert client.get("/api/v1/system/users", headers=_headers(dean_token)).status_code == 403

    # Dept director row-level isolation (director_w2 bound to 外二科)
    w2_token = _login(client, "director_w2", "Dept@2026")
    me = client.get("/api/v1/auth/me", headers=_headers(w2_token)).json()
    assert me["role"] == "dept_director"
    assert me["department_name"] == "外二科"

    # Director can view own overview
    own = client.get("/api/v1/dashboard/overview", headers=_headers(w2_token))
    assert own.status_code == 200
    assert len(own.json()["department_breakdown"]) == 1
    assert own.json()["department_breakdown"][0]["department_name"] == "外二科"

    # Director blocked from viewing another department (id=1 is 内一科)
    cross = client.get("/api/v1/dashboard/overview?department_id=1", headers=_headers(w2_token))
    assert cross.status_code == 403


def test_dashboard_periods_and_suspect_detection(client: TestClient):
    token = _login(client, "dean", "Dean@2026")
    for period in ("day", "week", "month", "year"):
        r = client.get(f"/api/v1/dashboard/overview?period={period}&anchor_date=2026-11-30", headers=_headers(token))
        assert r.status_code == 200
        body = r.json()
        assert len(body["cards"]) == 8
        assert len(body["department_breakdown"]) == 14

    # 2026-09 has intentional missing data for 五官科 -> must flag suspect
    sep = client.get("/api/v1/dashboard/overview?period=month&anchor_date=2026-09-30", headers=_headers(token))
    assert sep.status_code == 200
    assert sep.json()["data_quality"]["status"] == "suspect"
    assert sep.json()["data_quality"]["period_suspect_records"] >= 3


def test_drg_and_case_traceability(client: TestClient):
    token = _login(client, "ops", "Ops@2026")
    ov = client.get("/api/v1/drg/overview", headers=_headers(token))
    assert ov.status_code == 200
    body = ov.json()
    assert body["summary"]["total_cases"] >= 160
    assert len(body["group_profit_ranking"]) > 0

    first_group = body["group_profit_ranking"][0]
    assert len(first_group["case_nos"]) == first_group["case_count"]

    comp = client.get(f"/api/v1/drg/groups/{first_group['drg_code']}/compare", headers=_headers(token))
    assert comp.status_code == 200
    assert comp.json()["case_count"] == first_group["case_count"]

    first_case_no = first_group["case_nos"][0]
    detail = client.get(f"/api/v1/drg/cases/{first_case_no}", headers=_headers(token))
    assert detail.status_code == 200
    assert len(detail.json()["fee_items"]) > 0


def test_insurance_five_reasonableness_audit(client: TestClient):
    token = _login(client, "auditor", "Audit@2026")
    res = client.get("/api/v1/insurance-audit/cases", headers=_headers(token))
    assert res.status_code == 200
    body = res.json()
    assert body["explicit_anomaly_cases"] > 0

    flagged_case = body["cases"][0]["case_no"]
    rep = client.get(f"/api/v1/insurance-audit/cases/{flagged_case}", headers=_headers(token))
    assert rep.status_code == 200
    dims = rep.json()["dimensions"]
    assert len(dims) == 5
    verdicts = {d["verdict"] for d in dims}
    assert any(v.startswith("无法判断") for v in verdicts) or "明确异常" in verdicts


def test_tcm_and_drg30_simulation(client: TestClient):
    token = _login(client, "dean", "Dean@2026")
    tcm = client.get("/api/v1/tcm/overview", headers=_headers(token))
    assert tcm.status_code == 200
    assert tcm.json()["policy_target_checker"]["target_pct"] == 40.0

    sim = client.get("/api/v1/tcm/drg30-simulation", headers=_headers(token))
    assert sim.status_code == 200
    assert sim.json()["effective_date"] == "2027-01-01"
    assert sim.json()["summary"]["simulated_cases"] > 0


def test_excel_template_and_alias_cleaning_upload(client: TestClient, tmp_path: Path):
    # Isolate write-side upload test to a temporary SQLite copy so data/hospital_insight.db is never mutated
    src_db = Path(__file__).resolve().parents[1] / "data" / "hospital_insight.db"
    temp_db = tmp_path / "test_upload_isolated.db"
    shutil.copy2(src_db, temp_db)
    temp_engine = create_engine(
        f"sqlite:///{temp_db}", connect_args={"check_same_thread": False}
    )
    TempSession = sessionmaker(autocommit=False, autoflush=False, bind=temp_engine)

    def _override_get_db():
        db = TempSession()
        try:
            yield db
        finally:
            db.close()

    prev_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_get_db
    try:
        token = _login(client, "ops", "Ops@2026")

        # Download all 3 templates
        for tpl in ("ops", "drg", "fee"):
            r = client.get(f"/api/v1/data-center/templates/{tpl}", headers=_headers(token))
            assert r.status_code == 200
            assert len(r.content) > 1000

        # Build a small Excel with dirty alias "外二科（泌尿外科）" and commit
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["统计日期", "科室", "门诊人次", "出院人数", "手术台次", "实际开放床日", "实际占用床日", "医疗收入(元)", "医疗支出(元)", "耗材支出(元)"])
        ws.append(["2026-12-01", "外二科（泌尿外科）", 35, 5, 3, 38, 33.0, 48000.0, 41000.0, 11000.0])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        insp = client.post(
            "/api/v1/data-center/upload/inspect",
            headers=_headers(token),
            data={"import_type": "ops"},
            files={"file": ("test_ops.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert insp.status_code == 200
        mapping = insp.json()["auto_mapping"]
        assert mapping["department"] == "科室"

        commit = client.post(
            "/api/v1/data-center/upload/commit",
            headers=_headers(token),
            data={"import_type": "ops", "column_mapping_json": json.dumps(mapping, ensure_ascii=False)},
            files={"file": ("test_ops.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert commit.status_code == 200
        cbody = commit.json()
        assert cbody["inserted_rows"] == 1
        assert cbody["cleaned_department_aliases"] == 1
    finally:
        if prev_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev_override
        temp_engine.dispose()


def test_reserved_integrations_contract(client: TestClient):
    token = _login(client, "admin", "Admin@2026")
    res = client.get("/api/v1/system/integrations/reserved", headers=_headers(token))
    assert res.status_code == 200
    body = res.json()
    assert body["ai_provider"]["enabled"] is False
    assert body["tracelens"]["enabled"] is False
    assert body["dingtalk"]["enabled"] is False


def test_department_analytics_and_isolation(client: TestClient):
    # Dean sees all 14 departments in panorama
    dean_token = _login(client, "dean", "Dean@2026")
    pano = client.get("/api/v1/departments/analytics/panorama?month=2026-11", headers=_headers(dean_token))
    assert pano.status_code == 200
    pbody = pano.json()
    assert pbody["department_count"] == 14
    w2 = next(d for d in pbody["departments"] if d["department_name"] == "外二科")

    # Department detail includes 6-section report, expense decomposition, DRG groups & anomalies
    det = client.get(f"/api/v1/departments/analytics/{w2['department_id']}/detail?month=2026-11", headers=_headers(dean_token))
    assert det.status_code == 200
    dbody = det.json()
    assert dbody["department"]["name"] == "外二科"
    assert len(dbody["report_sections"]) == 6
    assert len(dbody["expense_decomposition"]) > 0
    assert len(dbody["drg_groups"]) > 0
    assert len(dbody["anomalies"]) > 0

    # Dept director row-level isolation enforced on panorama & cross-department detail
    w2_token = _login(client, "director_w2", "Dept@2026")
    w2_pano = client.get("/api/v1/departments/analytics/panorama?month=2026-11", headers=_headers(w2_token))
    assert w2_pano.status_code == 200
    assert w2_pano.json()["department_count"] == 1
    assert w2_pano.json()["departments"][0]["department_name"] == "外二科"

    cross = client.get("/api/v1/departments/analytics/1/detail?month=2026-11", headers=_headers(w2_token))
    assert cross.status_code == 403
