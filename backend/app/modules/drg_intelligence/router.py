from collections import defaultdict
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles, resolve_department_scope, write_audit_log
from app.models.tables import Department, User
from app.modules.drg_intelligence.calculations import (
    ZERO,
    calc_completeness_pct,
    calc_cv_pct,
    calc_drg_balance,
    calc_mean,
    calc_stdev,
    calc_surplus_ratio_pct,
    sum_money,
    to_decimal,
)
from app.modules.drg_intelligence.models import (
    DrgIntelAnalysisRule,
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelEvidenceRecord,
    DrgIntelExpenseCategory,
    DrgIntelExpenseItem,
    DrgIntelGroup,
    DrgIntelIndicatorDict,
    DrgIntelSettlement,
)
from app.modules.drg_intelligence.case_structure_service import (
    build_case_structure_overview,
)
from app.modules.drg_intelligence.cockpit_service import (
    build_cockpit_group_detail,
    build_cockpit_overview,
)
from app.modules.drg_intelligence.comparability_service import (
    build_comparability_overview,
)
from app.modules.drg_intelligence.complexity_service import (
    build_complexity_overview,
)
from app.modules.drg_intelligence.cost_variance_service import (
    build_cost_variance_overview,
)
from app.modules.drg_intelligence.seed_synthetic import DRG_VERSION, seed_drg_intelligence_foundation

router = APIRouter(prefix="/api/v1/drg-intel/foundation", tags=["DRG Intelligence 数据基础 (Task 04.0)"])
cockpit_router = APIRouter(prefix="/api/v1/drg-intel/cockpit", tags=["DRG 运营驾驶舱 (Task 04.1)"])
case_structure_router = APIRouter(prefix="/api/v1/drg-intel/case-structure", tags=["DRG 病例结构全景 (Task 04.2.1)"])
complexity_router = APIRouter(prefix="/api/v1/drg-intel/complexity", tags=["DRG 病例复杂程度特征分层 (Task 04.2.2)"])
comparability_router = APIRouter(prefix="/api/v1/drg-intel/comparability", tags=["DRG 病例可比性与异质性 (Task 04.2.3)"])
cost_variance_router = APIRouter(prefix="/api/v1/drg-intel/cost-variance", tags=["DRG 组内费用差异诊断 (Task 04.2.4)"])

DEMO_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": "该分组版本仅为模拟数据标签，不代表当前地区实际医保政策或有效支付标准。",
}


def _d2f(val: Optional[Decimal]) -> Optional[float]:
    return float(val) if val is not None else None


@router.get("/summary")
def get_foundation_summary(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    q_cases = db.query(DrgIntelCase)
    if scoped_dept_id is not None:
        q_cases = q_cases.filter(DrgIntelCase.department_id == scoped_dept_id)
    if month:
        q_cases = q_cases.filter(DrgIntelCase.month_key == month)
    cases = q_cases.all()
    case_ids = [c.id for c in cases]

    settlements = (
        db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(case_ids)).all()
        if case_ids
        else []
    )
    profiles = (
        db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(case_ids)).all()
        if case_ids
        else []
    )
    items = (
        db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id.in_(case_ids)).all()
        if case_ids
        else []
    )

    # Scoped metadata counts (strictly respect department isolation for dept_director or department_id filter)
    if scoped_dept_id is not None:
        dept_count = 1
        scope_label = "所属科室范围" if current_user.role == "dept_director" else "指定科室范围"
        scoped_group_ids = {
            r[0]
            for r in db.query(DrgIntelCaseGrouping.drg_group_id)
            .filter(
                DrgIntelCaseGrouping.is_current == True,  # noqa: E712
                DrgIntelCaseGrouping.case_id.in_(case_ids),
            )
            .distinct()
            .all()
        } if case_ids else set()
        drg_group_count = len(scoped_group_ids)
    else:
        dept_count = db.query(Department).count()
        scope_label = "全院范围"
        drg_group_count = db.query(DrgIntelGroup).count()

    complete_settlements = [s for s in settlements if s.settlement_status == "settled"]
    missing_payable_cnt = sum(1 for s in settlements if s.settlement_status == "missing_payable")
    zero_payable_cnt = sum(1 for s in settlements if s.settlement_status == "zero_payable")
    unclassified_items_cnt = sum(1 for i in items if i.is_unclassified)
    incomplete_quality_cnt = sum(1 for p in profiles if not p.quality_data_complete)

    total_payable = sum_money(s.drg_payable for s in complete_settlements if s.drg_payable is not None)
    total_cost_settled = sum_money(s.actual_total_cost for s in complete_settlements if s.actual_total_cost is not None)
    total_balance = calc_drg_balance(total_payable, total_cost_settled) if complete_settlements else None
    surplus_pct = calc_surplus_ratio_pct(total_payable, total_cost_settled) if complete_settlements else None

    return {
        **DEMO_POLICY_META,
        "month_filter": month,
        "department_scope": scoped_dept_id,
        "scope_label": scope_label,
        "counts": {
            "departments": dept_count,
            "drg_groups": drg_group_count,
            "cases": len(cases),
            "expense_items": len(items),
            "expense_categories": db.query(DrgIntelExpenseCategory).count(),
            "indicator_definitions": db.query(DrgIntelIndicatorDict).count(),
            "analysis_rules": db.query(DrgIntelAnalysisRule).count(),
            "evidence_records": db.query(DrgIntelEvidenceRecord).count(),
        },
        "data_quality": {
            "settled_cases": len(complete_settlements),
            "missing_payable_cases": missing_payable_cnt,
            "zero_payable_cases": zero_payable_cnt,
            "unclassified_expense_items": unclassified_items_cnt,
            "incomplete_quality_cases": incomplete_quality_cnt,
            "data_completeness_pct": calc_completeness_pct(len(complete_settlements), len(cases)),
        },
        "economic_summary_settled_only": {
            "drg_payable_total": _d2f(total_payable),
            "actual_total_cost": _d2f(total_cost_settled),
            "drg_balance": _d2f(total_balance),
            "surplus_ratio_pct": surplus_pct,
            "caliber_notice": "DRG 收支差额 = DRG 拨付金额 - 实际医疗费用，仅为当前管理分析口径，不等同于医院财务利润。",
        },
        "months_available": sorted({c.month_key for c in db.query(DrgIntelCase.month_key).distinct().all()}),
    }


@router.get("/indicators")
def list_drg_intel_indicators(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.query(DrgIntelIndicatorDict).order_by(DrgIntelIndicatorDict.id.asc()).all()
    return [
        {
            "code": r.code,
            "cn_name": r.cn_name,
            "business_definition": r.business_definition,
            "formula": r.formula,
            "scope": r.scope,
            "data_source": r.data_source,
            "unit": r.unit,
            "missing_value_policy": r.missing_value_policy,
            "limitations": r.limitations,
            "version": r.version,
        }
        for r in rows
    ]


@router.get("/expense-categories")
def list_expense_categories(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    cats = db.query(DrgIntelExpenseCategory).order_by(DrgIntelExpenseCategory.display_order.asc()).all()

    q_cases = db.query(DrgIntelCase.id)
    if scoped_dept_id is not None:
        q_cases = q_cases.filter(DrgIntelCase.department_id == scoped_dept_id)
    if month:
        q_cases = q_cases.filter(DrgIntelCase.month_key == month)
    case_ids = [r[0] for r in q_cases.all()]

    items = (
        db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id.in_(case_ids)).all()
        if case_ids
        else []
    )
    sum_by_cat: dict[int, Decimal] = defaultdict(lambda: ZERO)
    cnt_by_cat: dict[int, int] = defaultdict(int)
    for it in items:
        sum_by_cat[it.category_id] = sum_by_cat[it.category_id] + to_decimal(it.raw_amount)
        cnt_by_cat[it.category_id] += 1

    grand_total = sum_money(sum_by_cat.values())
    return {
        **DEMO_POLICY_META,
        "grand_total_amount": float(grand_total),
        "categories": [
            {
                "code": c.code,
                "level1_name": c.level1_name,
                "level2_examples": c.level2_examples,
                "is_unclassified_bucket": c.is_unclassified_bucket,
                "rule_version": c.rule_version,
                "item_count": cnt_by_cat[c.id],
                "total_amount": float(to_decimal(sum_by_cat[c.id])),
                "ratio_pct": float(((sum_by_cat[c.id] / grand_total) * Decimal("100")).quantize(Decimal("0.01"))) if grand_total > ZERO else None,
            }
            for c in cats
        ],
    }


@router.get("/groups")
def list_drg_intel_groups(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    q_groups = db.query(DrgIntelGroup)
    if scoped_dept_id is not None:
        q_groups = q_groups.filter(DrgIntelGroup.department_id == scoped_dept_id)
    groups = q_groups.order_by(DrgIntelGroup.drg_code.asc()).all()
    dept_map = {d.id: d.name for d in db.query(Department).all()}

    q_cases = db.query(DrgIntelCase)
    if scoped_dept_id is not None:
        q_cases = q_cases.filter(DrgIntelCase.department_id == scoped_dept_id)
    if month:
        q_cases = q_cases.filter(DrgIntelCase.month_key == month)
    cases_by_id = {c.id: c for c in q_cases.all()}

    groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            DrgIntelCaseGrouping.case_id.in_(list(cases_by_id.keys())),
        )
        .all()
        if cases_by_id
        else []
    )
    settlements = (
        {
            s.case_id: s
            for s in db.query(DrgIntelSettlement)
            .filter(DrgIntelSettlement.case_id.in_(list(cases_by_id.keys())))
            .all()
        }
        if cases_by_id
        else {}
    )

    cids_by_group: dict[int, list[int]] = defaultdict(list)
    for gp in groupings:
        cids_by_group[gp.drg_group_id].append(gp.case_id)

    result = []
    for g in groups:
        cids = cids_by_group.get(g.id, [])
        g_cases = [cases_by_id[cid] for cid in cids]
        g_setts = [settlements[cid] for cid in cids if cid in settlements]
        settled = [s for s in g_setts if s.settlement_status == "settled"]

        costs = [s.actual_total_cost for s in g_setts if s.actual_total_cost is not None]
        pay_sum = sum_money(s.drg_payable for s in settled if s.drg_payable is not None) if settled else None
        cost_settled_sum = sum_money(s.actual_total_cost for s in settled if s.actual_total_cost is not None) if settled else None
        all_cost_sum = sum_money(costs) if costs else None

        result.append({
            **DEMO_POLICY_META,
            "drg_group_id": g.id,
            "drg_code": g.drg_code,
            "drg_name": g.drg_name,
            "drg_version": g.drg_version,
            "mdc_code": g.mdc_code,
            "department_id": g.department_id,
            "department_name": dept_map.get(g.department_id, ""),
            "base_weight": g.base_weight,
            "case_count": len(g_cases),
            "settled_case_count": len(settled),
            "drg_payable_total": _d2f(pay_sum),
            "actual_total_cost": _d2f(all_cost_sum),
            "drg_balance": _d2f(calc_drg_balance(pay_sum, cost_settled_sum)),
            "surplus_ratio_pct": calc_surplus_ratio_pct(pay_sum, cost_settled_sum),
            "avg_case_cost": _d2f(calc_mean(costs)),
            "cost_stdev": _d2f(calc_stdev(costs)),
            "cost_cv_pct": calc_cv_pct(costs),
            "avg_los": _d2f(calc_mean([Decimal(c.los_days) for c in g_cases])),
            "data_completeness_pct": calc_completeness_pct(len(settled), len(g_cases)),
        })
    return result


@router.get("/cases/{case_uid}")
def get_drg_intel_case(
    case_uid: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, None)
    q = db.query(DrgIntelCase).filter(DrgIntelCase.case_uid == case_uid)
    if scoped_dept_id is not None:
        q = q.filter(DrgIntelCase.department_id == scoped_dept_id)
    case = q.first()
    if not case:
        raise HTTPException(status_code=404, detail="未找到该病例或无权查看该科室病例")

    dept = db.get(Department, case.department_id)
    grouping = db.query(DrgIntelCaseGrouping).filter(
        DrgIntelCaseGrouping.case_id == case.id,
        DrgIntelCaseGrouping.is_current == True,  # noqa: E712
    ).first()
    group = db.get(DrgIntelGroup, grouping.drg_group_id) if grouping else None
    settlement = db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id == case.id).first()
    profile = db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id == case.id).first()
    items = db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id == case.id).order_by(DrgIntelExpenseItem.id.asc()).all()

    return {
        **DEMO_POLICY_META,
        "case": {
            "case_uid": case.case_uid,
            "case_no": case.case_no,
            "department_id": case.department_id,
            "department_name": dept.name if dept else "",
            "month_key": case.month_key,
            "admit_date": case.admit_date.isoformat(),
            "discharge_date": case.discharge_date.isoformat(),
            "los_days": case.los_days,
            "gender": case.gender,
            "age": case.age,
            "physician_code": case.physician_code,
            "insurance_type": case.insurance_type,
            "source_dataset": case.source_dataset,
            "source_record_id": case.source_record_id,
            "data_version": case.data_version,
            "is_demo": case.is_demo,
        },
        "grouping": {
            "drg_code": group.drg_code if group else None,
            "drg_name": group.drg_name if group else None,
            "drg_version": grouping.drg_version if grouping else None,
            "grouping_status": grouping.grouping_status if grouping else "ungrouped",
            "rule_version": grouping.rule_version if grouping else None,
        },
        "settlement": {
            "drg_payable": _d2f(settlement.drg_payable) if settlement else None,
            "actual_total_cost": _d2f(settlement.actual_total_cost) if settlement else None,
            "drg_balance": _d2f(settlement.drg_balance) if settlement else None,
            "surplus_ratio_pct": settlement.surplus_ratio_pct if settlement else None,
            "settlement_status": settlement.settlement_status if settlement else "missing",
            "calc_rule_version": settlement.calc_rule_version if settlement else None,
        },
        "clinical_profile": {
            "main_diag_code": profile.main_diag_code if profile else None,
            "main_diag_name": profile.main_diag_name if profile else None,
            "complication_level": profile.complication_level if profile else None,
            "surgery_code": profile.surgery_code if profile else None,
            "surgery_name": profile.surgery_name if profile else None,
            "surgery_complexity": profile.surgery_complexity if profile else None,
            "severity_tier": profile.severity_tier if profile else None,
            "quality_data_complete": profile.quality_data_complete if profile else False,
            "quality_eval_status": profile.quality_eval_status if profile else "无法评价",
            "has_complication_event": profile.has_complication_event if profile else None,
            "readmission_30d": profile.readmission_30d if profile else None,
            "mortality_flag": profile.mortality_flag if profile else None,
        },
        "expense_items_sum": float(sum_money(i.raw_amount for i in items)),
        "expense_items": [
            {
                "id": i.id,
                "raw_item_name": i.raw_item_name,
                "raw_subject": i.raw_subject,
                "raw_amount": float(to_decimal(i.raw_amount)),
                "standard_category": i.standard_category,
                "sub_category": i.sub_category,
                "is_unclassified": i.is_unclassified,
                "unit_price": float(to_decimal(i.unit_price)),
                "quantity": i.quantity,
                "occurred_date": i.occurred_date.isoformat() if i.occurred_date else None,
                "classification_rule_version": i.classification_rule_version,
                "source_record_id": i.source_record_id,
            }
            for i in items
        ],
    }


@router.post("/reseed")
def reseed_drg_intel(
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    result = seed_drg_intelligence_foundation(db, reset=True)
    write_audit_log(db, current_user, "reseed_drg_intelligence_demo", "drg_intelligence", result)
    return result


@cockpit_router.get("/overview")
def get_cockpit_overview(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    drg_version: Optional[str] = Query(default=None),
    drg_code: Optional[str] = Query(default=None),
    sort_by: str = Query(
        default="priority_score",
        pattern=r"^(priority_score|drg_balance|loss_case_ratio|case_count|cost_cv_pct|trend_delta)$",
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_cockpit_overview(
        db=db,
        month=month,
        department_id=scoped_dept_id,
        drg_version=drg_version,
        drg_code=drg_code,
        sort_by=sort_by,
    )


@cockpit_router.get("/groups/{drg_code}")
def get_cockpit_group_detail(
    drg_code: str,
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    drg_version: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    detail = build_cockpit_group_detail(
        db=db,
        drg_code=drg_code,
        month=month,
        department_id=scoped_dept_id,
        drg_version=drg_version,
    )
    if not detail:
        raise HTTPException(status_code=404, detail="未找到该 DRG 病组或当前角色无权查看该科室病组")
    return detail


@case_structure_router.get("/overview")
def get_case_structure_overview(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    drg_version: Optional[str] = Query(default=None),
    drg_code: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_case_structure_overview(
        db=db,
        month=month,
        department_id=scoped_dept_id,
        drg_version=drg_version,
        drg_code=drg_code,
    )


@complexity_router.get("/overview")
def get_complexity_overview(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    drg_version: Optional[str] = Query(default=None),
    drg_code: Optional[str] = Query(default=None),
    complexity_tier: Optional[str] = Query(default=None, pattern=r"^(high|medium|low|undetermined)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_complexity_overview(
        db=db,
        month=month,
        department_id=scoped_dept_id,
        drg_version=drg_version,
        drg_code=drg_code,
        complexity_tier=complexity_tier,
    )


@comparability_router.get("/overview")
def get_comparability_overview(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    drg_version: Optional[str] = Query(default=None),
    drg_code: Optional[str] = Query(default=None),
    comparability_status: Optional[str] = Query(
        default=None,
        pattern=r"^(directly_comparable|preliminary_comparable|requires_risk_adjustment|undetermined)$",
    ),
    heterogeneity_level: Optional[str] = Query(
        default=None,
        pattern=r"^(high|medium|low|insufficient_sample)$",
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_comparability_overview(
        db=db,
        month=month,
        department_id=scoped_dept_id,
        drg_version=drg_version,
        drg_code=drg_code,
        comparability_status=comparability_status,
        heterogeneity_level=heterogeneity_level,
    )


@cost_variance_router.get("/overview")
def get_cost_variance_overview(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[int] = Query(default=None),
    drg_version: Optional[str] = Query(default=None),
    drg_code: Optional[str] = Query(default=None),
    only_sufficient_sample: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_cost_variance_overview(
        db=db,
        month=month,
        department_id=scoped_dept_id,
        drg_version=drg_version,
        drg_code=drg_code,
        only_sufficient_sample=only_sufficient_sample,
    )
