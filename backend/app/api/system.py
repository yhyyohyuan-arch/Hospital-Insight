from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    ROLE_LABELS,
    ROLE_PERMISSIONS,
    get_current_user,
    hash_password,
    require_roles,
    write_audit_log,
)
from app.models.tables import AuditLog, Department, Hospital, IndicatorDefinition, User
from app.modules.ai.integrations.tracelens_client import ReservedTraceLensClient
from app.modules.ai.provider import ReservedAIProvider
from app.modules.clinical_pathway.interface import get_clinical_pathway_reserved_spec
from app.modules.his.adapter import MockHISAdapter
from app.modules.reporting.report_interface import ReservedDingTalkNotifier, ReservedReportGenerator

router = APIRouter(prefix="/api/v1/system", tags=["系统管理与预留接口"])


class HospitalConfigUpdate(BaseModel):
    name: Optional[str] = None
    hospital_level: Optional[str] = None
    default_period: Optional[str] = None
    attention_threshold_pct: Optional[float] = Field(default=None, ge=1.0, le=100.0)
    anomaly_threshold_pct: Optional[float] = Field(default=None, ge=1.0, le=200.0)
    consecutive_decline_periods: Optional[int] = Field(default=None, ge=2, le=6)
    tcm_reimbursement_target_pct: Optional[float] = Field(default=None, ge=1.0, le=100.0)
    audit_exam_ratio_pct: Optional[float] = Field(default=None, ge=5.0, le=90.0)
    audit_drug_ratio_pct: Optional[float] = Field(default=None, ge=5.0, le=90.0)
    audit_consumable_ratio_pct: Optional[float] = Field(default=None, ge=5.0, le=90.0)
    region_climate_profile: Optional[str] = Field(default=None, pattern="^(default|north|south|southwest)$")


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    full_name: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    role: str
    department_id: Optional[int] = None


class UserUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    role: Optional[str] = None
    department_id: Optional[int] = None
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)


@router.get("/departments")
def list_departments(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Department).filter(Department.is_active == True)  # noqa: E712
    if current_user.role == "dept_director" and current_user.department_id:
        q = q.filter(Department.id == current_user.department_id)
    depts = q.order_by(Department.has_inpatient.desc(), Department.id.asc()).all()
    return [
        {
            "id": d.id,
            "code": d.code,
            "name": d.name,
            "category": d.category,
            "has_inpatient": d.has_inpatient,
            "has_drg": d.has_drg,
            "open_beds": d.open_beds,
        }
        for d in depts
    ]


@router.get("/settings")
def get_hospital_settings(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    hosp = db.query(Hospital).first()
    if not hosp:
        raise HTTPException(status_code=404, detail="医院配置未初始化")
    return {
        "id": hosp.id,
        "name": hosp.name,
        "hospital_level": hosp.hospital_level,
        "default_period": hosp.default_period,
        "attention_threshold_pct": hosp.attention_threshold_pct,
        "anomaly_threshold_pct": hosp.anomaly_threshold_pct,
        "consecutive_decline_periods": hosp.consecutive_decline_periods,
        "tcm_reimbursement_target_pct": hosp.tcm_reimbursement_target_pct,
        "audit_exam_ratio_pct": hosp.audit_exam_ratio_pct,
        "audit_drug_ratio_pct": hosp.audit_drug_ratio_pct,
        "audit_consumable_ratio_pct": hosp.audit_consumable_ratio_pct,
        "region_climate_profile": hosp.region_climate_profile,
        "updated_at": hosp.updated_at.isoformat() if hosp.updated_at else None,
    }


@router.put("/settings")
def update_hospital_settings(
    payload: HospitalConfigUpdate,
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    hosp = db.query(Hospital).first()
    if not hosp:
        raise HTTPException(status_code=404, detail="医院配置未初始化")
    updates = payload.model_dump(exclude_none=True)
    for k, v in updates.items():
        setattr(hosp, k, v)
    db.commit()
    db.refresh(hosp)
    write_audit_log(db, current_user, "update_settings", "hospital_settings", updates)
    return {
        "message": "系统配置已更新",
        "settings": {
            "name": hosp.name,
            "hospital_level": hosp.hospital_level,
            "default_period": hosp.default_period,
            "attention_threshold_pct": hosp.attention_threshold_pct,
            "anomaly_threshold_pct": hosp.anomaly_threshold_pct,
            "consecutive_decline_periods": hosp.consecutive_decline_periods,
            "tcm_reimbursement_target_pct": hosp.tcm_reimbursement_target_pct,
        },
    }


@router.get("/indicators")
def list_indicator_definitions(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.query(IndicatorDefinition).order_by(IndicatorDefinition.id.asc()).all()
    return [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "dimension": r.dimension,
            "unit": r.unit,
            "business_definition": r.business_definition,
            "formula": r.formula,
            "period_type": r.period_type,
            "data_source": r.data_source,
            "owner_department": r.owner_department,
            "polarity": r.polarity,
            "validation_rule": r.validation_rule,
            "version": r.version,
            "is_visible": r.is_visible,
        }
        for r in rows
    ]


@router.get("/roles")
def list_roles(_user: User = Depends(get_current_user)):
    return [
        {
            "role": code,
            "label": ROLE_LABELS[code],
            "permissions": perms,
            "row_level_isolation": code == "dept_director",
        }
        for code, perms in ROLE_PERMISSIONS.items()
    ]


@router.get("/users")
def list_users(
    _user: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "full_name": u.full_name,
            "role": u.role,
            "role_label": ROLE_LABELS.get(u.role, u.role),
            "department_id": u.department_id,
            "department_name": u.department.name if u.department else None,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat(),
        }
        for u in users
    ]


@router.post("/users")
def create_user(
    payload: UserCreateRequest,
    current_user: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    if payload.role not in ROLE_PERMISSIONS:
        raise HTTPException(status_code=400, detail="无效的角色类型")
    if payload.role == "dept_director" and not payload.department_id:
        raise HTTPException(status_code=400, detail="科主任角色必须绑定所属科室")
    if db.query(User).filter(User.username == payload.username).first():
        raise HTTPException(status_code=400, detail="该用户名已存在")

    user = User(
        username=payload.username.strip(),
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        department_id=payload.department_id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    write_audit_log(db, current_user, "create_user", f"user:{user.username}", {"role": user.role})
    return {"id": user.id, "username": user.username, "message": "用户创建成功"}


@router.put("/users/{user_id}")
def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    current_user: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.role is not None:
        if payload.role not in ROLE_PERMISSIONS:
            raise HTTPException(status_code=400, detail="无效的角色类型")
        user.role = payload.role
    if payload.department_id is not None:
        user.department_id = payload.department_id
    if payload.is_active is not None:
        if user.id == current_user.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="不能停用当前登录的管理员账号")
        user.is_active = payload.is_active
    if payload.password:
        user.password_hash = hash_password(payload.password)
    db.commit()
    write_audit_log(db, current_user, "update_user", f"user:{user.username}")
    return {"message": "用户信息已更新"}


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    _user: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
    return [
        {
            "id": l.id,
            "username": l.username,
            "role": l.role,
            "role_label": ROLE_LABELS.get(l.role, l.role),
            "action": l.action,
            "resource": l.resource,
            "detail_json": l.detail_json,
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]


@router.get("/integrations/reserved")
def get_reserved_integrations(_user: User = Depends(get_current_user)):
    return {
        "his": MockHISAdapter().test_connection(),
        "dingtalk": ReservedDingTalkNotifier().status(),
        "ai_provider": ReservedAIProvider().status(),
        "tracelens": ReservedTraceLensClient().status(),
        "report_center": {
            "status": "reserved",
            "capabilities": [c.model_dump() for c in ReservedReportGenerator().list_capabilities()],
        },
        "clinical_pathway": get_clinical_pathway_reserved_spec(),
        "department_analytics_standalone": {
            "status": "reserved",
            "planned_endpoint": "GET /api/v1/departments/analytics/reserved",
            "message": "独立科室经营分析专页已预留接口；当前阶段可在“全院经营驾驶舱”与“DRG 运营分析”中按科室筛选查看。",
        },
    }


class SmartNavRequest(BaseModel):
    query: str = ""


@router.post("/smart-nav")
def smart_navigation(
    payload: SmartNavRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.modules.smart_nav.service import NAV_CATALOG, resolve_smart_navigation

    perms = set(ROLE_PERMISSIONS.get(current_user.role, []))
    allowed = {item["route"] for item in NAV_CATALOG}
    if "data_center:read" not in perms:
        allowed.discard("/data-center")
        allowed.discard("/quick-upload")
    if "settings:read" not in perms and "users:manage" not in perms:
        allowed.discard("/system")
    dept_names = [d.name for d in db.query(Department).filter(Department.is_active == True).all()]  # noqa: E712
    return resolve_smart_navigation(payload.query, allowed_routes=allowed, department_names=dept_names)
