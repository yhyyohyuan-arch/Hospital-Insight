import json
import random
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.calculations import (
    CALC_RULE_VERSION,
    ZERO,
    calc_drg_balance,
    calc_surplus_ratio_pct,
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

SOURCE_DATASET = "DRG_INTEL_DEMO_V1"
DATA_VERSION = "v1.0"
CLASSIFICATION_RULE_VERSION = "expense_cat_v1.0"
DRG_VERSION = "CHS-DRG 2.0"

EXPENSE_CATEGORIES_SEED = [
    ("CAT_DRUG", "药品", "西药、中成药、中药饮片", False, 1),
    ("CAT_EXAM", "检查检验", "临床检验、影像学检查、其他辅助检查", False, 2),
    ("CAT_SURG", "手术麻醉", "手术操作费、麻醉操作与监护费", False, 3),
    ("CAT_CONS", "医用耗材", "普通医用耗材、植入及高值耗材", False, 4),
    ("CAT_THERAPY", "治疗康复", "常规治疗、物理康复治疗", False, 5),
    ("CAT_TCM", "中医服务", "针灸、推拿、艾灸、拔罐、穴位贴敷等", False, 6),
    ("CAT_BED", "床位护理", "住院床位费、分级护理费", False, 7),
    ("CAT_OTHER", "其他及未分类", "未匹配标准科目的原始费用及杂项", True, 8),
]

INDICATOR_DICT_SEED = [
    ("case_count", "病例数量", "统计范围内符合筛选条件的去标识化出院结算病例总数。", "COUNT(DISTINCT case_uid)", "全院/科室/DRG病组/月份", "drg_intel_cases", "例", "无记录返回 0", "仅统计已入库病例，不含在院未结算患者"),
    ("drg_payable_total", "DRG 拨付金额", "统计范围内病例对应 DRG 医保可拨付标准金额合计。", "SUM(drg_payable)", "全院/科室/DRG病组/单病例", "drg_intel_settlements", "元", "缺失拨付记录不按 0 补齐，单独计入缺失统计", "为预估/结算拨付口径，可能与年终清算存在差异"),
    ("actual_total_cost", "实际医疗费用", "统计范围内病例实际发生的全部住院费用明细合计。", "SUM(expense_items.raw_amount)", "全院/科室/DRG病组/单病例", "drg_intel_expense_items / drg_intel_settlements", "元", "费用明细缺失时标示不可汇总", "不含院外购药及未入账费用"),
    ("case_drg_balance", "病例收支差额", "单病例 DRG 拨付金额减去实际医疗费用。", "drg_payable - actual_total_cost", "单病例", "drg_intel_settlements", "元", "拨付或实际费用任一缺失时返回 None（不可计算）", "仅代表当前定义下的 DRG 管理分析收支差额，不等于医院财务利润"),
    ("group_drg_balance", "病组收支差额", "同一 DRG 病组内可结算病例的 DRG 拨付总额减去实际费用总额。", "SUM(drg_payable) - SUM(actual_total_cost)", "DRG病组", "drg_intel_settlements + drg_intel_case_groupings", "元", "仅汇总拨付和费用均完整的病例，并标注缺失例数", "不等于病组完整财务净利润，未扣除间接分摊成本"),
    ("surplus_ratio_pct", "结余比", "DRG 收支差额占 DRG 拨付金额的百分比。", "(drg_payable - actual_total_cost) / drg_payable × 100%", "单病例/DRG病组/科室", "drg_intel_settlements", "%", "当拨付金额缺失或等于 0 时必须返回 None（不可计算），严禁返回 0", "受病例结构与权重影响，不宜脱离复杂度直接横向攀比"),
    ("avg_case_cost", "平均病例费用", "统计范围内病例实际医疗费用的算术平均值。", "SUM(actual_total_cost) / COUNT(valid_cases)", "DRG病组/科室/全院", "drg_intel_settlements", "元", "无有效病例时返回 None", "易受极端高费用重症病例拉高，需配合标准差与中位数观察"),
    ("cost_stdev", "费用标准差", "同病组内各病例实际医疗费用的总体标准差，衡量费用离散程度。", "PSTDEV(actual_total_cost)", "DRG病组", "drg_intel_settlements", "元", "样本量 < 2 时返回 None", "仅反映统计离散度，不代表临床诊疗是否合理"),
    ("cost_cv_pct", "费用变异系数 CV", "费用标准差与平均病例费用之比的百分比，用于跨病组比较离散程度。", "PSTDEV(actual_total_cost) / MEAN(actual_total_cost) × 100%", "DRG病组", "drg_intel_settlements", "%", "样本量 < 2 或均值为 0 时返回 None", "样本量过小时波动较大，需标注样本量"),
    ("avg_los", "平均住院日", "统计范围内出院病例实际住院天数的平均值。", "SUM(los_days) / COUNT(cases)", "DRG病组/科室/全院", "drg_intel_cases", "天", "无有效病例时返回 None", "受病情严重程度与合并症显著影响"),
    ("group_case_count", "病组病例数", "归属于特定 DRG 病组且处于当前有效分组状态的病例总数。", "COUNT(DISTINCT case_id WHERE is_current = TRUE)", "DRG病组", "drg_intel_case_groupings", "例", "无病例返回 0", "同一病例在同一版本仅计入唯一有效分组"),
    ("data_completeness_pct", "数据完整率", "拨付、费用、分组及基础临床字段均完整的病例占总病例数的比例。", "COUNT(complete_cases) / COUNT(total_cases) × 100%", "数据集/月份/科室/病组", "drg_intel_cases + settlements + clinical_profiles", "%", "总病例数为 0 时返回 None", "数据完整率偏低时应降低分析结论置信等级"),
]

ANALYSIS_RULES_SEED = [
    ("RULE_COST_DISPERSION", "同病组费用离散度监控", "rule_v1.0", "variance", {"cv_threshold_pct": 20.0, "min_sample_size": 5}, "同病组样本量 ≥ 5 且费用 CV ≥ 20% 时标记待核查，不直接判定异常。"),
    ("RULE_MISSING_PAYABLE", "DRG 拨付缺失与零拨付拦截", "rule_v1.0", "data_quality", {"allow_zero_division": False}, "拨付缺失或为 0 时结余比强制返回不可计算，并计入数据完整率扣减。"),
    ("RULE_UNCLASSIFIED_KEEP", "未分类费用原样保留规则", "rule_v1.0", "classification", {"bucket_code": "CAT_OTHER"}, "无法匹配既定映射规则的原始费用项目保留在“其他及未分类”，严禁强行归类。"),
    ("RULE_QUALITY_BOUNDARY", "医疗质量数据缺失边界规则", "rule_v1.0", "clinical_safety", {"default_when_missing": "无法评价"}, "缺少并发症/再入院/死亡观察数据时必须显示“无法评价”，不得默认正常或置零。"),
]

# 24 DRG Groups across 9 inpatient clinical departments (CHS-DRG 2.0)
DRG_GROUPS_SEED = [
    ("BR13", "脑卒中，伴并发症或合并症", "MDCB", "内一科", 1.38, 6650.0, 10, False, "I63.900", "脑梗死", None, None),
    ("BR23", "其他脑缺血性疾病，伴并发症或合并症", "MDCB", "内一科", 0.96, 6650.0, 8, False, "I67.800", "脑缺血", None, None),
    ("FR23", "心力衰竭、休克，伴并发症或合并症", "MDCF", "内一科", 1.26, 6650.0, 9, False, "I50.900", "心力衰竭", None, None),
    ("FR43", "心绞痛，伴并发症或合并症", "MDCF", "内一科", 0.89, 6650.0, 7, False, "I20.900", "心绞痛", None, None),
    ("ES33", "呼吸系统感染炎症，伴并发症或合并症", "MDCE", "内二科", 0.92, 6650.0, 8, False, "J18.900", "社区获得性肺炎", None, None),
    ("ET23", "慢性气道阻塞病，伴并发症或合并症", "MDCE", "内二科", 1.08, 6650.0, 9, False, "J44.100", "慢阻肺急性加重", None, None),
    ("GZ19", "其他消化系统疾病", "MDCG", "内二科", 0.68, 6650.0, 6, False, "K29.500", "慢性胃炎", None, None),
    ("KS13", "糖尿病，伴并发症或合并症", "MDCK", "内二科", 0.94, 6650.0, 8, False, "E11.900", "2型糖尿病", None, None),
    ("GE19", "伴穿孔、化脓、坏疽等阑尾切除术", "MDCG", "外一科", 1.45, 6650.0, 7, True, "K35.200", "急性阑尾炎伴穿孔", "47.0100", "腹腔镜下阑尾切除术"),
    ("GF35", "腹股沟疝及股疝手术，不伴并发症或合并症", "MDCG", "外一科", 1.12, 6650.0, 5, True, "K40.900", "腹股沟疝", "53.0001", "腹股沟疝无张力修补术"),
    ("GB33", "小肠、大肠大手术，伴并发症或合并症", "MDCG", "外一科", 2.42, 6650.0, 12, True, "K56.600", "肠梗阻", "45.7900", "部分肠切除吻合术"),
    ("MC19", "阴茎及泌尿生殖系统手术", "MDCM", "外二科", 1.32, 6650.0, 6, True, "N20.000", "肾结石/输尿管结石", "56.0001", "输尿管镜钬激光碎石术"),
    ("LU19", "肾及尿路感染", "MDCL", "外二科", 0.76, 6650.0, 6, False, "N39.000", "泌尿道感染", None, None),
    ("LS13", "肾炎及肾病，伴并发症或合并症", "MDCL", "外二科", 1.05, 6650.0, 8, False, "N04.900", "肾病综合征", None, None),
    ("BY11", "颅脑损伤，伴严重并发症或合并症", "MDCB", "外三科", 2.35, 6650.0, 14, True, "S06.500", "创伤性硬膜下出血", "01.3100", "硬膜下血肿钻孔引流术"),
    ("IE33", "除股骨以外的下肢骨手术，伴并发症或合并症", "MDCI", "外三科", 1.85, 6650.0, 11, True, "S82.200", "胫腓骨骨折", "79.3600", "胫骨骨折切开复位内固定术"),
    ("IC43", "关节其他手术，伴并发症或合并症", "MDCI", "外三科", 1.72, 6650.0, 10, True, "M17.900", "膝关节骨关节病", "80.2600", "关节镜下清理成形术"),
    ("NB13", "女性生殖系统重建手术，伴并发症或合并症", "MDCN", "妇产科", 1.24, 6650.0, 7, True, "N81.100", "盆腔器官脱垂", "70.5001", "阴道前后壁修补术"),
    ("NS19", "女性生殖系统感染", "MDCN", "妇产科", 0.72, 6650.0, 6, False, "N73.900", "盆腔炎性疾病", None, None),
    ("DT19", "中耳炎及上呼吸道感染", "MDCD", "五官科", 0.65, 6650.0, 5, False, "H66.900", "化脓性中耳炎", None, None),
    ("DF29", "鼻腔、鼻窦手术", "MDCD", "五官科", 1.18, 6650.0, 6, True, "J32.900", "慢性鼻窦炎", "22.6300", "鼻内镜下鼻窦开放术"),
    ("ES35", "呼吸系统感染炎症，不伴并发症或合并症", "MDCE", "小儿科", 0.58, 6650.0, 5, False, "J20.900", "小儿急性支气管炎", None, None),
    ("GW19", "食管炎、胃肠炎", "MDCG", "小儿科", 0.52, 6650.0, 4, False, "A09.900", "小儿急性胃肠炎", None, None),
    ("IU29", "颈腰背疾病", "MDCI", "疼痛科", 0.88, 6650.0, 8, False, "M51.200", "腰椎间盘突出症", None, None),
]


def seed_drg_intelligence_foundation(db: Session, reset: bool = False) -> dict[str, Any]:
    """
    可重复生成 DRG Intelligence Task 04.0 合成模拟数据基础：
    - 复用现有 14 个科室（不修改原有科室表）
    - 24 个 DRG 病组（CHS-DRG 2.0）
    - 600 例合成去标识化病例（2026-06 ~ 2026-11，每月 100 例）
    - 每例 12~16 条费用明细，严格保证明细之和 == 病例实际总费用（0 误差）
    - 包含缺失拨付、零拨付、未分类费用、缺失医疗质量数据、高复杂度合理差异病例
    """
    existing_cnt = db.query(DrgIntelCase).count()
    if existing_cnt > 0 and not reset:
        return {"status": "already_seeded", "cases": existing_cnt}

    if reset:
        db.query(DrgIntelEvidenceRecord).delete()
        db.query(DrgIntelExpenseItem).delete()
        db.query(DrgIntelClinicalProfile).delete()
        db.query(DrgIntelSettlement).delete()
        db.query(DrgIntelCaseGrouping).delete()
        db.query(DrgIntelCase).delete()
        db.query(DrgIntelGroup).delete()
        db.commit()

    # 1. Seed 8 Expense Categories
    cat_by_code: dict[str, DrgIntelExpenseCategory] = {}
    for code, name, ex, is_uncls, order in EXPENSE_CATEGORIES_SEED:
        cat = db.query(DrgIntelExpenseCategory).filter(DrgIntelExpenseCategory.code == code).first()
        if not cat:
            cat = DrgIntelExpenseCategory(
                code=code, level1_name=name, level2_examples=ex,
                is_unclassified_bucket=is_uncls, rule_version=CLASSIFICATION_RULE_VERSION,
                display_order=order,
            )
            db.add(cat)
            db.flush()
        cat_by_code[code] = cat

    # 2. Seed 12 Indicator Dictionary entries
    for row in INDICATOR_DICT_SEED:
        if not db.query(DrgIntelIndicatorDict).filter(DrgIntelIndicatorDict.code == row[0]).first():
            db.add(DrgIntelIndicatorDict(
                code=row[0], cn_name=row[1], business_definition=row[2], formula=row[3],
                scope=row[4], data_source=row[5], unit=row[6], missing_value_policy=row[7],
                limitations=row[8], version="dict_v1.0",
            ))

    # 3. Seed Analysis Rules
    for rcode, rname, rver, rcat, thresh, desc in ANALYSIS_RULES_SEED:
        if not db.query(DrgIntelAnalysisRule).filter(DrgIntelAnalysisRule.rule_code == rcode).first():
            db.add(DrgIntelAnalysisRule(
                rule_code=rcode, rule_name=rname, rule_version=rver, category=rcat,
                threshold_json=json.dumps(thresh, ensure_ascii=False), description=desc, is_active=True,
            ))

    # 4. Load existing 14 departments (read-only reuse)
    dept_by_name = {d.name: d for d in db.query(Department).all()}

    # 5. Seed 24 DRG Groups
    groups: list[tuple[DrgIntelGroup, tuple]] = []
    for tpl in DRG_GROUPS_SEED:
        gcode, gname, mdc, dname, wt, rate, blos, is_surg, *_ = tpl
        dept = dept_by_name[dname]
        grp = DrgIntelGroup(
            drg_code=gcode, drg_name=gname, drg_version=DRG_VERSION, mdc_code=mdc,
            department_id=dept.id, base_weight=wt, benchmark_rate=rate,
            benchmark_los=blos, is_surgical=is_surg, is_active=True,
        )
        db.add(grp)
        db.flush()
        groups.append((grp, tpl))

    # 6. Deterministic synthetic generator (600 cases across 6 months: 2026-06..2026-11)
    rng = random.Random(20260400)
    months = [(2026, 6), (2026, 7), (2026, 8), (2026, 9), (2026, 10), (2026, 11)]
    ins_types = ["城乡居民医保", "城镇职工医保", "异地医保"]

    total_items = 0
    unclassified_items = 0
    missing_payable_cases = 0
    zero_payable_cases = 0
    incomplete_quality_cases = 0

    seq = 0
    for yr, mo in months:
        mkey = f"{yr}-{mo:02d}"
        for local_i in range(100):  # 100 cases/month -> 600 cases total
            seq += 1
            grp, tpl = groups[(seq - 1) % len(groups)]
            _, _, _, dname, wt, rate, blos, is_surg, diag_code, diag_name, surg_code, surg_name = tpl

            case_uid = f"DI-{yr}{mo:02d}-{seq:04d}"
            case_no = f"SYN{yr}{mo:02d}{seq:04d}"
            admit_day = rng.randint(1, 18)
            admit_d = date(yr, mo, admit_day)

            # Complexity tier (includes legitimate high-complexity cases)
            comp_roll = rng.random()
            if comp_roll < 0.22:
                comp_level, sev_tier, los_mult, cost_mult = "严重并发症", "高", rng.uniform(1.25, 1.55), rng.uniform(1.18, 1.42)
            elif comp_roll < 0.65:
                comp_level, sev_tier, los_mult, cost_mult = "一般并发症", "中", rng.uniform(0.92, 1.18), rng.uniform(0.92, 1.12)
            else:
                comp_level, sev_tier, los_mult, cost_mult = "无", "低", rng.uniform(0.70, 0.98), rng.uniform(0.75, 0.96)

            los = max(2, int(round(blos * los_mult)))
            disch_d = admit_d + timedelta(days=los)
            if disch_d.month != mo:
                disch_d = date(yr, mo, 28)
                los = max(2, (disch_d - admit_d).days)

            gender = None if seq % 47 == 0 else ("男" if seq % 2 == 0 else "女")
            age = None if seq % 53 == 0 else (rng.randint(1, 12) if dname == "小儿科" else rng.randint(22, 82))

            case = DrgIntelCase(
                case_uid=case_uid,
                case_no=case_no,
                department_id=grp.department_id,
                month_key=mkey,
                admit_date=admit_d,
                discharge_date=disch_d,
                los_days=los,
                gender=gender,
                age=age,
                physician_code=f"{grp.drg_code[:2]}-DOC-{(seq % 4) + 1:02d}",
                insurance_type=ins_types[seq % len(ins_types)],
                source_dataset=SOURCE_DATASET,
                source_record_id=f"RAW-CASE-{seq:05d}",
                data_version=DATA_VERSION,
                is_demo=True,
            )
            db.add(case)
            db.flush()

            # Exactly 1 current grouping per case
            db.add(DrgIntelCaseGrouping(
                case_id=case.id,
                drg_group_id=grp.id,
                drg_version=DRG_VERSION,
                is_current=True,
                grouping_status="grouped",
                rule_version="grouping_v1.0",
            ))

            # Clinical profile + medical quality foundation (missing != 0 or normal)
            q_complete = (seq % 5 != 0)  # 20% cases intentionally lack follow-up quality data
            if not q_complete:
                incomplete_quality_cases += 1
            db.add(DrgIntelClinicalProfile(
                case_id=case.id,
                main_diag_code=diag_code,
                main_diag_name=diag_name,
                other_diags="I10.x00 原发性高血压" if comp_level != "无" else None,
                complication_level=None if seq % 37 == 0 else comp_level,
                surgery_code=surg_code,
                surgery_name=surg_name,
                surgery_complexity=("复杂手术" if (is_surg and sev_tier == "高") else ("常规手术" if is_surg else "无手术")),
                severity_tier=None if seq % 37 == 0 else sev_tier,
                has_complication_event=(comp_level == "严重并发症") if q_complete else None,
                readmission_30d=(seq % 29 == 0) if q_complete else None,
                mortality_flag=False if q_complete else None,
                other_quality_metrics_json=json.dumps({"unplanned_reoperation": False}, ensure_ascii=False) if q_complete else None,
                quality_observation_window="出院后30日观察窗" if q_complete else None,
                quality_data_complete=q_complete,
                quality_eval_status="待人工结合病历评价（数据已留档）" if q_complete else "无法评价",
            ))

            # Build 12~16 itemized ExpenseItems covering all 8 Level-1 categories
            base_cost = wt * rate * cost_mult
            raw_items: list[tuple[str, str, str, str, float, float]] = [
                ("CAT_DRUG", "西药费", "西药", "主病基础治疗西药", round(base_cost * rng.uniform(0.14, 0.22), 2), float(los)),
                ("CAT_DRUG", "西药费", "西药", "并发症辅助调控药物", round(base_cost * rng.uniform(0.04, 0.08), 2), float(max(1, los - 1))),
                ("CAT_DRUG", "中成药费", "中成药", "辩证中成药制剂", round(base_cost * rng.uniform(0.03, 0.06), 2), 2.0),
                ("CAT_DRUG", "中药饮片费", "中药饮片", "个体化中药饮片汤剂", round(base_cost * rng.uniform(0.04, 0.09), 2), float(los)),
                ("CAT_EXAM", "检验费", "临床检验", "血常规/生化全套检验", round(base_cost * rng.uniform(0.07, 0.11), 2), 2.0),
                ("CAT_EXAM", "检查费", "影像检查", "CT/超声辅助诊断检查", round(base_cost * rng.uniform(0.06, 0.10), 2), 1.0),
                ("CAT_EXAM", "其他检查费", "其他检查", "心电图及动态监护检查", round(base_cost * rng.uniform(0.02, 0.04), 2), 1.0),
                ("CAT_THERAPY", "治疗费", "常规治疗", "静脉输液与基础临床治疗", round(base_cost * rng.uniform(0.05, 0.09), 2), float(los)),
                ("CAT_THERAPY", "康复费", "康复治疗", "住院功能康复训练", round(base_cost * rng.uniform(0.02, 0.04), 2), 3.0),
                ("CAT_TCM", "中医治疗费", "中医适宜技术", "针灸/推拿/穴位贴敷治疗", round(base_cost * rng.uniform(0.05, 0.11), 2), float(los)),
                ("CAT_BED", "床位费", "床位费", "普通住院病床费", round(55.0 * los, 2), float(los)),
                ("CAT_BED", "护理费", "护理费", "分级临床护理费", round(38.0 * los, 2), float(los)),
                ("CAT_CONS", "卫生材料费", "普通耗材", "一次性无菌输液与诊疗耗材", round(base_cost * rng.uniform(0.05, 0.10), 2), 2.0),
            ]
            if is_surg:
                raw_items.append(("CAT_SURG", "手术费", "手术操作", f"{surg_name}", round(base_cost * rng.uniform(0.12, 0.18), 2), 1.0))
                raw_items.append(("CAT_SURG", "麻醉费", "麻醉监护", "术中麻醉与术后镇痛监护", round(base_cost * rng.uniform(0.05, 0.08), 2), 1.0))
                raw_items.append(("CAT_CONS", "高值材料费", "植入材料", "手术专用耗材及植入材料", round(base_cost * rng.uniform(0.10, 0.18), 2), 1.0))

            # Intentionally include unclassified expense items on ~8% of cases (never force-categorized!)
            if seq % 12 == 0:
                raw_items.append(("CAT_OTHER", "院内杂项未映射科目", "未分类", "历史遗留未映射特殊服务费", round(rng.uniform(45.0, 260.0), 2), 1.0))
                unclassified_items += 1

            expense_objs: list[DrgIntelExpenseItem] = []
            exact_case_cost = ZERO
            for idx_item, (cat_code, raw_subj, sub_c, item_name, amt, qty) in enumerate(raw_items, start=1):
                cat = cat_by_code[cat_code]
                amt_d = to_decimal(amt)
                exact_case_cost = exact_case_cost + amt_d
                uprice_d = to_decimal(amt_d / to_decimal(qty)) if qty > 0 else amt_d
                expense_objs.append(DrgIntelExpenseItem(
                    case_id=case.id,
                    category_id=cat.id,
                    raw_item_name=item_name,
                    raw_subject=raw_subj,
                    raw_amount=amt_d,
                    unit_price=uprice_d,
                    quantity=qty,
                    occurred_date=admit_d + timedelta(days=min(los - 1, idx_item % max(1, los))),
                    standard_category=cat.level1_name,
                    sub_category=sub_c,
                    is_unclassified=cat.is_unclassified_bucket,
                    classification_rule_version=CLASSIFICATION_RULE_VERSION,
                    source_dataset=SOURCE_DATASET,
                    source_record_id=f"RAW-EXP-{seq:05d}-{idx_item:02d}",
                    data_version=DATA_VERSION,
                ))
            db.bulk_save_objects(expense_objs)
            total_items += len(expense_objs)

            # Settlement record (separate from expense items; includes intentional missing & zero payable cases)
            if seq % 40 == 0:
                payable = None
                s_status = "missing_payable"
                missing_payable_cases += 1
            elif seq % 75 == 0:
                payable = ZERO
                s_status = "zero_payable"
                zero_payable_cases += 1
            else:
                payable = to_decimal(wt * rate * rng.uniform(0.96, 1.04))
                s_status = "settled"

            balance = calc_drg_balance(payable, exact_case_cost)
            surplus_pct = calc_surplus_ratio_pct(payable, exact_case_cost)

            db.add(DrgIntelSettlement(
                case_id=case.id,
                drg_payable=payable,
                actual_total_cost=exact_case_cost,
                drg_balance=balance,
                surplus_ratio_pct=surplus_pct,
                settlement_status=s_status,
                calc_rule_version=CALC_RULE_VERSION,
                source_dataset=SOURCE_DATASET,
                data_version=DATA_VERSION,
            ))

    # Dataset-level provenance record
    db.add(DrgIntelEvidenceRecord(
        evidence_uid=f"EVD-{SOURCE_DATASET}-{DATA_VERSION}",
        entity_type="dataset",
        entity_id=SOURCE_DATASET,
        source_dataset=SOURCE_DATASET,
        source_record_id="SEED-GENERATOR-20260400",
        data_version=DATA_VERSION,
        classification_rule_version=CLASSIFICATION_RULE_VERSION,
        calc_rule_version=CALC_RULE_VERSION,
        summary_json=json.dumps({
            "cases": seq,
            "groups": len(groups),
            "expense_items": total_items,
            "unclassified_items": unclassified_items,
            "missing_payable_cases": missing_payable_cases,
            "zero_payable_cases": zero_payable_cases,
            "incomplete_quality_cases": incomplete_quality_cases,
            "is_demo": True,
        }, ensure_ascii=False),
    ))
    db.commit()

    return {
        "status": "seeded",
        "source_dataset": SOURCE_DATASET,
        "data_version": DATA_VERSION,
        "drg_groups": len(groups),
        "cases": seq,
        "expense_items": total_items,
        "unclassified_items": unclassified_items,
        "missing_payable_cases": missing_payable_cases,
        "zero_payable_cases": zero_payable_cases,
        "incomplete_quality_cases": incomplete_quality_cases,
    }
