"""Representative DEMO_ONLY synthetic dataset seeder for Hospital Insight 3.0.

Covers:
- Normal matched orders (drug, exam, lab, treatment, surgery)
- Valid unexecuted orders (cancelled, stopped, postponed, patient_refused, scheduled)
- Abnormal executions (unexecuted_alert, unordered_execution, dosage_mismatch, post_stop_execution, timing_anomaly, billing_mismatch)
- Duplicate exam within 24h & antibiotic without lab culture
- Formal rules vs informal clinical pathway rule (skipped)
- DRG 2.0 approved version & DRG 3.0 demo version with 10-category parsed items, structured diff, impact simulation & remediation loop
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.models import DrgIntelCase, DrgIntelGroup
from app.modules.hi3.clinical_service import run_compliance_rule_engine
from app.modules.hi3.drg_version_service import compute_version_diff, run_hospital_impact_analysis
from app.modules.hi3.models import (
    Hi3ClinicalOrder,
    Hi3ComplianceRule,
    Hi3DrgParsedItem,
    Hi3DrgPolicyDocument,
    Hi3DrgPolicyVersion,
    Hi3OrderExecution,
    Hi3RemediationTask,
)


def seed_hi3_foundation(db: Session) -> dict[str, int]:
    """Idempotently seed HI 3.0 DEMO_ONLY synthetic data."""
    if db.query(Hi3ComplianceRule).count() > 0:
        return {"seeded": 0}

    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # 1. Versioned Compliance Rules (including 1 informal clinical pathway rule that must NOT be enforced)
    rules = [
        Hi3ComplianceRule(rule_code="RULE-ORD-001", version="1.0.0", rule_name="有效医嘱未执行核查", domain="consistency", alert_type="unexecuted_order", risk_level="high", is_mandatory=True, clinical_pathway_formal=False, source_basis="医疗质量安全核心制度（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-ORD-002", version="1.0.0", rule_name="无医嘱执行记录核查", domain="consistency", alert_type="unordered_execution", risk_level="high", is_mandatory=True, clinical_pathway_formal=False, source_basis="医嘱管理规范（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-ORD-003", version="1.0.0", rule_name="执行内容与医嘱一致性核查", domain="consistency", alert_type="content_mismatch", risk_level="high", is_mandatory=True, clinical_pathway_formal=False, source_basis="给药与治疗核对制度（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-ORD-004", version="1.0.0", rule_name="剂量/频次/途径/数量一致性核查", domain="drug", alert_type="dosage_mismatch", risk_level="medium", is_mandatory=True, clinical_pathway_formal=False, source_basis="处方与医嘱调配规范（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-ORD-005", version="1.0.0", rule_name="已停止医嘱继续执行核查", domain="consistency", alert_type="post_stop_execution", risk_level="high", is_mandatory=True, clinical_pathway_formal=False, source_basis="医嘱停止与撤销闭环规范（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-ORD-006", version="1.0.0", rule_name="医嘱执行时间窗口核查", domain="consistency", alert_type="timing_anomaly", risk_level="low", is_mandatory=True, clinical_pathway_formal=False, source_basis="护理执行时效参考（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-BIL-001", version="1.0.0", rule_name="病历、执行与收费三方一致性核查", domain="consistency", alert_type="emr_exec_billing_mismatch", risk_level="medium", is_mandatory=True, clinical_pathway_formal=False, source_basis="医保基金监管与收费合规规范（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-EXM-001", version="1.0.0", rule_name="24小时内同项目重复检查检验识别", domain="duplicate_exam", alert_type="duplicate_exam", risk_level="medium", is_mandatory=True, clinical_pathway_formal=False, source_basis="检查检验结果互认与合理检查规范（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-ABX-001", version="1.0.0", rule_name="抗菌药物使用前病原学送检核查", domain="antibiotic", alert_type="antibiotic_rule", risk_level="medium", is_mandatory=True, clinical_pathway_formal=False, source_basis="抗菌药物临床应用管理办法（合成演示）"),
        Hi3ComplianceRule(rule_code="RULE-CPW-DRAFT", version="0.1.0", rule_name="未正式建制临床路径参考条目（不得强制判定）", domain="treatment_surgery", alert_type="informal_pathway", risk_level="low", is_mandatory=False, clinical_pathway_formal=False, source_basis="院内草案（未正式立项）"),
    ]
    db.add_all(rules)
    db.flush()

    # Pick real synthetic case codes from drg_intel_cases if available
    dept_map = {d.id: d.name for d in db.query(Department).all()}
    sample_cases = db.query(DrgIntelCase).limit(4).all()
    c1 = sample_cases[0].case_no if len(sample_cases) > 0 else "DEMO-CASE-001"
    c2 = sample_cases[1].case_no if len(sample_cases) > 1 else "DEMO-CASE-002"
    c3 = sample_cases[2].case_no if len(sample_cases) > 2 else "DEMO-CASE-003"
    d1 = dept_map.get(sample_cases[0].department_id, "呼吸内科") if len(sample_cases) > 0 else "呼吸内科"
    d2 = dept_map.get(sample_cases[1].department_id, "外二科") if len(sample_cases) > 1 else "外二科"
    d3 = dept_map.get(sample_cases[2].department_id, "心内科") if len(sample_cases) > 2 else "心内科"

    # 2. Clinical Orders covering all 5 categories & boundary statuses
    o_norm = Hi3ClinicalOrder(order_no="ORD-3001", case_code=c1, department_code="DEPT-01", department_name=d1, order_category="drug", item_code="DRUG-001", item_name="氨溴索注射液", dosage="30mg", frequency="bid", route="iv", planned_qty=2, unit="支", order_status="completed", ordered_by="张医生", ordered_at=now - timedelta(hours=10), scheduled_at=now - timedelta(hours=9))
    o_cancel = Hi3ClinicalOrder(order_no="ORD-3002", case_code=c1, department_code="DEPT-01", department_name=d1, order_category="exam", item_code="EXM-002", item_name="心脏超声", planned_qty=1, unit="次", order_status="cancelled", status_reason="病情变化医生主动取消", ordered_by="张医生", ordered_at=now - timedelta(hours=8), scheduled_at=now - timedelta(hours=7))
    o_refuse = Hi3ClinicalOrder(order_no="ORD-3003", case_code=c1, department_code="DEPT-01", department_name=d1, order_category="treatment", item_code="TRT-001", item_name="雾化吸入治疗", planned_qty=1, unit="次", order_status="patient_refused", status_reason="患者自诉不适拒绝本次雾化", ordered_by="张医生", ordered_at=now - timedelta(hours=6), scheduled_at=now - timedelta(hours=5))
    o_future = Hi3ClinicalOrder(order_no="ORD-3004", case_code=c1, department_code="DEPT-01", department_name=d1, order_category="lab", item_code="LAB-001", item_name="次日晨血常规", planned_qty=1, unit="次", order_status="scheduled", status_reason="次日07:00计划采血", ordered_by="张医生", ordered_at=now - timedelta(hours=1), scheduled_at=now + timedelta(hours=10))
    o_unexec = Hi3ClinicalOrder(order_no="ORD-3005", case_code=c2, department_code="DEPT-02", department_name=d2, order_category="treatment", item_code="TRT-002", item_name="术后切口换药", planned_qty=1, unit="次", order_status="active", ordered_by="李医生", ordered_at=now - timedelta(hours=12), scheduled_at=now - timedelta(hours=8))
    o_dosage = Hi3ClinicalOrder(order_no="ORD-3006", case_code=c2, department_code="DEPT-02", department_name=d2, order_category="drug", item_code="DRUG-002", item_name="头孢呋辛钠注射液", is_antibiotic=True, dosage="1.5g", frequency="q12h", route="ivgtt", planned_qty=2, unit="瓶", order_status="active", ordered_by="李医生", ordered_at=now - timedelta(hours=9), scheduled_at=now - timedelta(hours=8))
    o_stop = Hi3ClinicalOrder(order_no="ORD-3007", case_code=c2, department_code="DEPT-02", department_name=d2, order_category="drug", item_code="DRUG-003", item_name="低分子肝素钙", dosage="4100IU", frequency="qd", route="ih", planned_qty=1, unit="支", order_status="stopped", stopped_at=now - timedelta(hours=5), status_reason="术前停用抗凝", ordered_by="李医生", ordered_at=now - timedelta(hours=14), scheduled_at=now - timedelta(hours=6))
    o_dup1 = Hi3ClinicalOrder(order_no="ORD-3008", case_code=c3, department_code="DEPT-03", department_name=d3, order_category="exam", item_code="EXM-CT01", item_name="胸部CT平扫", planned_qty=1, unit="次", order_status="completed", ordered_by="王医生", ordered_at=now - timedelta(hours=16), scheduled_at=now - timedelta(hours=15))
    o_dup2 = Hi3ClinicalOrder(order_no="ORD-3009", case_code=c3, department_code="DEPT-03", department_name=d3, order_category="exam", item_code="EXM-CT01", item_name="胸部CT平扫", planned_qty=1, unit="次", order_status="completed", ordered_by="王医生", ordered_at=now - timedelta(hours=6), scheduled_at=now - timedelta(hours=5))
    o_surg = Hi3ClinicalOrder(order_no="ORD-3010", case_code=c2, department_code="DEPT-02", department_name=d2, order_category="surgery", item_code="SURG-001", item_name="腹腔镜胆囊切除术", planned_qty=1, unit="台", order_status="completed", ordered_by="李医生", ordered_at=now - timedelta(hours=20), scheduled_at=now - timedelta(hours=18))

    db.add_all([o_norm, o_cancel, o_refuse, o_future, o_unexec, o_dosage, o_stop, o_dup1, o_dup2, o_surg])
    db.flush()

    # 3. Order Executions
    execs = [
        Hi3OrderExecution(exec_no="EXE-3001", order_id=o_norm.id, case_code=c1, department_code="DEPT-01", exec_category="drug", item_code="DRUG-001", item_name="氨溴索注射液", actual_dosage="30mg", actual_frequency="bid", actual_route="iv", actual_qty=2, executor_name="护师A", executed_at=now - timedelta(hours=9), emr_documented=True, billed_flag=True, billed_amount=36.0),
        Hi3OrderExecution(exec_no="EXE-3002", order_id=o_dosage.id, case_code=c2, department_code="DEPT-02", exec_category="drug", item_code="DRUG-002", item_name="头孢呋辛钠注射液", actual_dosage="3.0g", actual_frequency="q12h", actual_route="ivgtt", actual_qty=4, executor_name="护师B", executed_at=now - timedelta(hours=8), emr_documented=True, billed_flag=True, billed_amount=128.0),
        Hi3OrderExecution(exec_no="EXE-3003", order_id=o_stop.id, case_code=c2, department_code="DEPT-02", exec_category="drug", item_code="DRUG-003", item_name="低分子肝素钙", actual_dosage="4100IU", actual_frequency="qd", actual_route="ih", actual_qty=1, executor_name="护师B", executed_at=now - timedelta(hours=3), emr_documented=True, billed_flag=True, billed_amount=68.0),
        Hi3OrderExecution(exec_no="EXE-3004", order_id=None, case_code=c3, department_code="DEPT-03", exec_category="treatment", item_code="TRT-009", item_name="心电监护（无医嘱）", actual_qty=1, executor_name="护师C", executed_at=now - timedelta(hours=4), emr_documented=False, billed_flag=True, billed_amount=90.0),
        Hi3OrderExecution(exec_no="EXE-3005", order_id=o_dup1.id, case_code=c3, department_code="DEPT-03", exec_category="exam", item_code="EXM-CT01", item_name="胸部CT平扫", actual_qty=1, executor_name="影像技师", executed_at=now - timedelta(hours=15), emr_documented=True, billed_flag=True, billed_amount=280.0),
        Hi3OrderExecution(exec_no="EXE-3006", order_id=o_dup2.id, case_code=c3, department_code="DEPT-03", exec_category="exam", item_code="EXM-CT01", item_name="胸部CT平扫", actual_qty=1, executor_name="影像技师", executed_at=now - timedelta(hours=5), emr_documented=True, billed_flag=False, billed_amount=0.0),
        Hi3OrderExecution(exec_no="EXE-3007", order_id=o_surg.id, case_code=c2, department_code="DEPT-02", exec_category="surgery", item_code="SURG-001", item_name="腹腔镜胆囊切除术", actual_qty=1, executor_name="手术室团队", executed_at=now - timedelta(hours=12), emr_documented=True, billed_flag=True, billed_amount=4200.0),
    ]
    db.add_all(execs)
    db.commit()

    # Run deterministic compliance engine
    run_compliance_rule_engine(db, reference_now=now)

    # 4. DRG 2.0 & 3.0 Synthetic Policy Versions (clearly marked DEMO_ONLY)
    v2 = Hi3DrgPolicyVersion(
        version_code="CHS-DRG-2.0-DEMO",
        version_name="CHS-DRG 2.0 分组方案（演示基线）",
        drg_generation="2.0",
        issuing_authority="国家医保局（演示合成口径）",
        source_channel="官方文件导入（演示）",
        published_date="2024-07-01",
        effective_date="2025-01-01",
        region="示范统筹区",
        applicable_scope="二级及以上定点医疗机构",
        review_status="approved",
        is_rules_complete=True,
        demo_only=True,
    )
    v3 = Hi3DrgPolicyVersion(
        version_code="CHS-DRG-3.0-DEMO",
        version_name="DRG 3.0 演示导入版（待正式文件替换）",
        drg_generation="3.0",
        issuing_authority="统筹区医保局（演示合成文件）",
        source_channel="官方文件导入（演示）",
        published_date="2026-08-01",
        effective_date="2027-01-01",
        region="示范统筹区",
        applicable_scope="二级及以上定点医疗机构（含中医优势病种）",
        review_status="approved",
        is_rules_complete=True,
        demo_only=True,
    )
    db.add_all([v2, v3])
    db.flush()
    v3.parent_version_id = v2.id

    doc2 = Hi3DrgPolicyDocument(version_id=v2.id, filename="CHS_DRG_2.0_Demo_Catalog.xlsx", file_ext="xlsx", file_hash="demo_hash_v2_001", file_size_bytes=20480, stored_path="data/drg_documents/CHS-DRG-2.0-DEMO/demo_v2.xlsx", parse_status="parsed", parsed_item_count=10, review_status="approved", reviewed_by="admin")
    doc3 = Hi3DrgPolicyDocument(version_id=v3.id, filename="CHS_DRG_3.0_Demo_Catalog.xlsx", file_ext="xlsx", file_hash="demo_hash_v3_001", file_size_bytes=22528, stored_path="data/drg_documents/CHS-DRG-3.0-DEMO/demo_v3.xlsx", parse_status="parsed", parsed_item_count=11, review_status="approved", reviewed_by="admin")
    doc3_fail = Hi3DrgPolicyDocument(version_id=v3.id, filename="DRG_3.0_Scan_Supplement.pdf", file_ext="pdf", file_hash="demo_hash_v3_fail", file_size_bytes=4096, stored_path="data/drg_documents/CHS-DRG-3.0-DEMO/demo_fail.pdf", is_supplement=True, parse_status="failed", parse_error="PDF 扫描件未提取到结构化文本，请 OCR 后点击重试", parsed_item_count=0, review_status="pending_review")
    db.add_all([doc2, doc3, doc3_fail])
    db.flush()

    # Pick real DRG group code from drg_intel_groups if present so impact analysis links to real synthetic cases
    grp = db.query(DrgIntelGroup).first()
    g_code = grp.drg_code if grp else "EB19"
    g_name = grp.drg_name if grp else "呼吸系统感染与炎症"

    v2_items = [
        ("grouping_rule", "GRP-RULE-01", "主诊断+手术操作入组规则", "全院通用", {"cc_mcc_split": True}, "P12", "第2章", "表2-1", "按主诊断与主要手术操作决定核心DRG组"),
        ("drg_group", g_code, g_name, "全院通用", {"weight": 1.15, "benchmark_cost": 9800}, "P45", "第4章", "附表1", f"{g_code} {g_name} 权重 1.15"),
        ("diagnosis_code", "J18.900", "肺炎，未特指", "呼吸/内科", {"mcc": False}, "P60", "附录A", "表A-1", "J18.900 归入呼吸系统感染组"),
        ("procedure_code", "51.2300", "腹腔镜胆囊切除术", "普外科", {"or_procedure": True}, "P88", "附录B", "表B-3", "51.2300 腹腔镜胆囊切除术"),
        ("drug_catalog", "DRUG-002", "头孢呋辛钠注射液", "全院通用", {"reimbursable": True, "limit": "限二线"}, "P102", "药品目录", "表C-1", "头孢呋辛钠注射液纳入常规支付"),
        ("treatment_item", "TRT-002", "术后切口换药", "外科", {"bundled": True}, "P110", "治疗项目", "表D-1", "包含于DRG打包支付"),
        ("exam_lab_item", "EXM-CT01", "胸部CT平扫", "全院通用", {"duplicate_window_h": 24}, "P115", "检查检验", "表E-1", "24小时内重复CT需临床指征说明"),
        ("medical_service", "SRV-001", "特级护理", "重症/病房", {"daily_cap": 1}, "P120", "医疗服务", "表F-1", "按日计费"),
        ("consumable", "MAT-001", "一次性腹腔镜穿刺器", "手术室", {"separate_pay": False}, "P128", "医用耗材", "表G-1", "纳入DRG病组打包"),
        ("payment_param", "PAY-BASE", "统筹区基准费率与特例单议阈值", "全院通用", {"base_rate": 8500, "outlier_ratio": 2.0}, "P140", "支付参数", "表H-1", "高倍率病例阈值2.0倍"),
    ]
    v3_items = [
        ("grouping_rule", "GRP-RULE-01", "主诊断+手术操作入组规则（细化中医优势病种）", "全院+中医优势病种", {"cc_mcc_split": True, "tcm_coeff": 1.08}, "P14", "第2章", "表2-1", "新增中医优势病种同病同效同价系数1.08"),
        ("drg_group", g_code, g_name, "全院通用", {"weight": 1.24, "benchmark_cost": 10540}, "P48", "第4章", "附表1", f"{g_code} {g_name} 权重调整为 1.24"),
        ("drg_group", "TCM-301", "中医优势病种-中风恢复期综合治疗组", "中医康复科", {"weight": 1.32, "benchmark_cost": 11200}, "P52", "第4章", "附表2", "新增中医优势病种独立DRG组"),
        ("diagnosis_code", "J18.900", "肺炎，未特指", "呼吸/内科", {"mcc": False}, "P62", "附录A", "表A-1", "J18.900 保持不变"),
        ("procedure_code", "51.2300", "腹腔镜胆囊切除术", "普外科", {"or_procedure": True, "day_surgery_eligible": True}, "P90", "附录B", "表B-3", "新增日间手术激励标识"),
        ("drug_catalog", "DRUG-002", "头孢呋辛钠注射液", "全院通用", {"reimbursable": True, "limit": "需病原学送检"}, "P105", "药品目录", "表C-1", "明确使用前需有病原学送检记录"),
        ("treatment_item", "TRT-002", "术后切口换药", "外科", {"bundled": True}, "P112", "治疗项目", "表D-1", "保持打包支付"),
        ("exam_lab_item", "EXM-CT01", "胸部CT平扫", "全院通用", {"duplicate_window_h": 48}, "P118", "检查检验", "表E-1", "重复检查监测窗口由24h延长至48h"),
        ("medical_service", "SRV-001", "特级护理", "重症/ICU", {"daily_cap": 1}, "P122", "医疗服务", "表F-1", "适用范围收窄至重症/ICU"),
        ("consumable", "MAT-001", "一次性腹腔镜穿刺器", "手术室", {"separate_pay": False, "集采限价": 320}, "P130", "医用耗材", "表G-1", "增加集采参考限价320元"),
        ("payment_param", "PAY-BASE", "统筹区基准费率与特例单议阈值", "全院通用", {"base_rate": 8500, "outlier_ratio": 1.8}, "P144", "支付参数", "表H-1", "高倍率特例单议阈值由2.0倍调整为1.8倍"),
    ]

    for cat, code, name, scope, attrs, page, sec, tbl, ev in v2_items:
        db.add(Hi3DrgParsedItem(version_id=v2.id, document_id=doc2.id, entity_category=cat, item_code=code, item_name=name, applicable_scope=scope, attributes_json=json.dumps(attrs, ensure_ascii=False), source_page=page, source_section=sec, source_table_ref=tbl, evidence_text=ev))
    for cat, code, name, scope, attrs, page, sec, tbl, ev in v3_items:
        db.add(Hi3DrgParsedItem(version_id=v3.id, document_id=doc3.id, entity_category=cat, item_code=code, item_name=name, applicable_scope=scope, attributes_json=json.dumps(attrs, ensure_ascii=False), source_page=page, source_section=sec, source_table_ref=tbl, evidence_text=ev))
    db.commit()

    compute_version_diff(db, v2.id, v3.id)
    run_hospital_impact_analysis(db, v2.id, v3.id)

    # 5. Unified Remediation Closed Loop samples
    tasks = [
        Hi3RemediationTask(
            task_code="REM-3001",
            source_type="compliance_alert",
            source_ref_id="ALT-ABX-DEMO",
            title="抗菌药物使用前病原学送检率提升整改",
            department_name=d2,
            owner_name="李主任",
            requirement="在医嘱系统增加抗菌药物开立前送检提醒，确保送检率>=65%。",
            due_date="2026-12-31",
            evidence_note="已完成科室宣贯并启用前置提醒，抽检20例送检率达72%。",
            review_conclusion="经医务科复核，整改有效，达标关闭。",
            before_metrics_json=json.dumps({"submission_rate_pct": 48.5}, ensure_ascii=False),
            after_metrics_json=json.dumps({"submission_rate_pct": 72.0}, ensure_ascii=False),
            verification_status="verified_effective",
            demo_only=True,
        ),
        Hi3RemediationTask(
            task_code="REM-3002",
            source_type="drg_diff",
            source_ref_id=g_code,
            title=f"DRG 3.0 权重与重复检查窗口调整应对（{g_code}）",
            department_name=d1,
            owner_name="张主任",
            requirement="对照 DRG 3.0 演示文件更新科室病案首页编码质控清单，优化48小时内重复CT审核流程。",
            due_date="2027-01-15",
            before_metrics_json=json.dumps({"duplicate_ct_rate_pct": 6.4, "coding_score": 88.0}, ensure_ascii=False),
            after_metrics_json=json.dumps({}, ensure_ascii=False),
            verification_status="in_progress",
            demo_only=True,
        ),
    ]
    db.add_all(tasks)
    db.commit()
    return {"seeded": 1}
