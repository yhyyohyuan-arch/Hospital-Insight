from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import text

from app.api import auth, dashboard, data_center, department_analytics, drg, insurance_audit, system, tcm
from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.models import tables  # noqa: F401
from app.modules.data_processing.seed_demo import seed_demo_data
from app.modules.analysis_core.router import router as analysis_core_router
from app.modules.executive_brief.router import router as executive_brief_router
from app.modules.external_events.router import router as external_events_router
from app.modules.forecasts.router import router as forecasts_router
from app.modules.hi2_models import seed_hi2_foundation
from app.modules.hi3.migrate_hi3 import upgrade as upgrade_hi3
from app.modules.hi3.router import router as hi3_router
from app.modules.hi3.seed_hi3 import seed_hi3_foundation
from app.modules.hi31.migrate_hi31 import upgrade as upgrade_hi31
from app.modules.hi31.router import router as hi31_router
from app.modules.hi31.stage3_4_router import stage3_4_router as hi31_stage3_4_router
from app.modules.hi31.stage3_4_router import trace_ingest_router as hi31_trace_ingest_router
from app.modules.improvement_tracking.router import router as improvement_tracking_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.reports.router import router as reports_router
from app.modules.targets.router import router as targets_router
from app.modules.drg_intelligence import models as drg_intel_models  # noqa: F401
from app.modules.drg_intelligence.router import case_structure_router as drg_intel_case_structure_router
from app.modules.drg_intelligence.router import cockpit_router as drg_intel_cockpit_router
from app.modules.drg_intelligence.router import comparability_router as drg_intel_comparability_router
from app.modules.drg_intelligence.router import complexity_router as drg_intel_complexity_router
from app.modules.drg_intelligence.router import cost_variance_router as drg_intel_cost_variance_router
from app.modules.drg_intelligence.opportunity_router import opportunity_router as drg_intel_opportunity_router
from app.modules.drg_intelligence.router import router as drg_intel_router
from app.modules.drg_intelligence.seed_synthetic import seed_drg_intelligence_foundation


def _ensure_hospital_columns() -> None:
    """Idempotently add newly introduced Hospital settings columns on existing DBs."""
    from sqlalchemy import inspect as sa_inspect

    cols = {c["name"] for c in sa_inspect(engine).get_columns("hospitals")}
    ddls = [
        ("audit_exam_ratio_pct", "ALTER TABLE hospitals ADD COLUMN audit_exam_ratio_pct FLOAT NOT NULL DEFAULT 26.0"),
        ("audit_drug_ratio_pct", "ALTER TABLE hospitals ADD COLUMN audit_drug_ratio_pct FLOAT NOT NULL DEFAULT 38.0"),
        ("audit_consumable_ratio_pct", "ALTER TABLE hospitals ADD COLUMN audit_consumable_ratio_pct FLOAT NOT NULL DEFAULT 32.0"),
        ("region_climate_profile", "ALTER TABLE hospitals ADD COLUMN region_climate_profile VARCHAR(32) NOT NULL DEFAULT 'default'"),
    ]
    with engine.begin() as conn:
        for col_name, ddl in ddls:
            if col_name not in cols:
                conn.execute(text(ddl))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _ensure_hospital_columns()
    db = SessionLocal()
    try:
        upgrade_hi3(engine)
        upgrade_hi31(engine)
        if settings.AUTO_SEED_DEMO:
            seed_demo_data(db, reset=False)
            seed_drg_intelligence_foundation(db, reset=False)
            seed_hi2_foundation(db)
            seed_hi3_foundation(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="Hospital Insight API",
    description="医院经营分析与 DRG 精细化运营管理平台（客观数据驱动 · 证据可追溯 · 预留 AI/TraceLens/HIS/钉钉标准接口）",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(department_analytics.router)
app.include_router(data_center.router)
app.include_router(drg.router)
app.include_router(insurance_audit.router)
app.include_router(tcm.router)
app.include_router(system.router)
app.include_router(drg_intel_router)
app.include_router(drg_intel_cockpit_router)
app.include_router(drg_intel_case_structure_router)
app.include_router(drg_intel_complexity_router)
app.include_router(drg_intel_comparability_router)
app.include_router(drg_intel_cost_variance_router)
app.include_router(drg_intel_opportunity_router)
app.include_router(analysis_core_router)
app.include_router(executive_brief_router)
app.include_router(external_events_router)
app.include_router(improvement_tracking_router)
app.include_router(targets_router)
app.include_router(forecasts_router)
app.include_router(knowledge_router)
app.include_router(reports_router)
app.include_router(hi3_router)
app.include_router(hi31_router)
app.include_router(hi31_stage3_4_router)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.include_router(hi31_trace_ingest_router)


@app.get("/health", tags=["健康检查"])
def health_check():
    db_ok = False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False

    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "hospital_name": settings.HOSPITAL_DISPLAY_NAME,
        "database_dialect": settings.db_dialect,
        "database_connected": db_ok,
        "recommendations_enabled": False,
        "tracelens_connected": settings.TRACELENS_ENABLED,
    }


_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if (_FRONTEND_DIST / "index.html").is_file():
    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend_spa(full_path: str):
        if full_path.startswith(("api/", "docs", "redoc", "openapi.json")):
            raise HTTPException(status_code=404, detail="Not Found")
        target = (_FRONTEND_DIST / full_path).resolve()
        if full_path and target.is_file() and _FRONTEND_DIST in target.parents:
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if full_path.startswith("assets/") else {}
            return FileResponse(target, headers=headers)
        return FileResponse(_FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})
