import json
import random
from datetime import date, timedelta
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.tables import (
    CaseFeeDetail,
    DailyOperationalRecord,
    DataBatch,
    DataQualityRecord,
    Department,
    DepartmentAliasMapping,
    DrgCase,
    DrgVersionMapping,
    FeeCategoryMapping,
    Hospital,
    IndicatorDefinition,
    TcmAdvantageDisease,
    User,
)

DEPARTMENTS_SEED = [
    # 9 Inpatient + DRG departments
    ("N1K", "内一科", "inpatient", True, True, 48),
    ("N2K", "内二科", "inpatient", True, True, 45),
    ("W1K", "外一科", "inpatient", True, True, 42),
    ("W2K", "外二科", "inpatient", True, True, 38),
    ("W3K", "外三科", "inpatient", True, True, 40),
    ("FCK", "妇产科", "inpatient", True, True, 35),
    ("WGK", "五官科", "inpatient", True, True, 24),
    ("XEK", "小儿科", "inpatient", True, True, 30),
    ("TTK", "疼痛科", "inpatient", True, True, 28),
    # 5 Outpatient/Emergency-only departments (no inpatient beds / no DRG)
    ("ZYMZ", "中医门诊", "outpatient", False, False, 0),
    ("ZWBK", "治未病科", "outpatient", False, False, 0),
    ("KQK", "口腔科", "outpatient", False, False, 0),
    ("PFK", "皮肤科", "outpatient", False, False, 0),
    ("JZK", "急诊科", "outpatient", False, False, 0),
]

INDICATORS_SEED = [
    (
        "outpatient_visits", "门诊人次", "医疗服务量", "人次",
        "统计周期内全院或指定科室门急诊挂号接诊总人次。",
        "SUM(outpatient_visits)", "日/周/月/年", "医院门急诊汇总数据（DEMO）", "医务科",
        "higher_better", "数值必须为非负整数，且不能缺失统计日。",
    ),
    (
        "discharges", "出院人数", "医疗服务量", "人",
        "统计周期内全院或住院科室办理出院结算的总人数（仅限含住院病区科室）。",
        "SUM(discharges)", "日/周/月/年", "医院住院结算汇总（DEMO）", "医务科",
        "higher_better", "纯门急诊科室应为0；住院科室必须为非负整数。",
    ),
    (
        "surgeries", "手术台次", "医疗服务量", "台次",
        "统计周期内开展住院及门诊手术的总台次。",
        "SUM(surgeries)", "日/周/月/年", "手术麻醉统计汇总（DEMO）", "医务科/手术室",
        "higher_better", "数值必须为非负整数。",
    ),
    (
        "bed_occupancy_rate", "床位使用率", "资源利用", "%",
        "统计周期内实际占用总床日数与实际开放总床日数的比率。",
        "SUM(occupied_bed_days) / SUM(open_bed_days) × 100%", "日/周/月/年", "床位动态统计报表（DEMO）", "护理部/医务科",
        "target_band", "实际开放床日必须大于0；正常参考区间 75%~95%。",
    ),
    (
        "avg_los", "平均住院日", "资源利用", "天",
        "统计周期内出院患者实际占用总床日与出院总人数之比（演示口径）。",
        "SUM(occupied_bed_days) / SUM(discharges)", "日/周/月/年", "病案统计汇总（DEMO）", "病案室",
        "lower_better", "出院人数必须大于0，否则标记数据不足。",
    ),
    (
        "medical_revenue", "医疗收入", "经营情况", "万元",
        "统计周期内门诊与住院医疗业务总收入汇总（演示口径，不含财政补助）。",
        "SUM(medical_revenue)", "日/周/月/年", "财务科月/日收支汇总（DEMO）", "财务科",
        "higher_better", "数值不能为负数；与业务量应保持合理相关性。",
    ),
    (
        "medical_expense", "医疗支出", "经营情况", "万元",
        "统计周期内开展医疗服务发生的药品、耗材、人力及运行总支出汇总。",
        "SUM(medical_expense)", "日/周/月/年", "财务科支出汇总（DEMO）", "财务科",
        "lower_better", "数值不能为负数；耗材支出不得大于医疗总支出。",
    ),
    (
        "consumables_expense", "耗材支出", "成本控制", "万元",
        "统计周期内全院或科室医用耗材领用与计费总支出。",
        "SUM(consumables_expense)", "日/周/月/年", "设备/耗材管理汇总（DEMO）", "设备耗材科",
        "lower_better", "数值不能为负数，且不得超过同期医疗总支出。",
    ),
]

ALIAS_MAPPINGS_SEED = [
    ("外二科（泌尿外科）", "外二科", "医院历史报表常用括号别名归一化"),
    ("外二科(泌尿外科)", "外二科", "英文括号别名归一化"),
    ("泌尿外科", "外二科", "专科名称映射至院内标准科室"),
    ("儿科", "小儿科", "简称归一化"),
    ("耳鼻喉科", "五官科", "历史报表别名映射"),
    ("眼科", "五官科", "并入五官科口径"),
]

FEE_MAPPINGS_SEED = [
    ("西药费", "药品费用", "主病治疗药物", False, False, "常规西药"),
    ("抗菌药物费", "药品费用", "抗菌药物", False, True, "抗菌药物专项监控"),
    ("中成药费", "药品费用", "中成药", True, False, "计入中医药特色统计"),
    ("中药饮片费", "药品费用", "中药饮片", True, False, "计入中医药特色统计"),
    ("麻醉药品费", "药品费用", "麻醉及镇痛药品", False, False, "术中麻醉与术后镇痛"),
    ("检验费", "检查检验费用", "临床检验", False, False, "血尿生化免疫等"),
    ("检查费", "检查检验费用", "影像及辅助检查", False, False, "CT/MRI/超声/心电图"),
    ("治疗费", "治疗费用", "常规治疗", False, False, "输液/换药/吸氧等"),
    ("中医治疗费", "治疗费用", "中医适宜技术", True, False, "针灸/推拿/艾灸/拔罐/穴位贴敷"),
    ("手术费", "手术及材料费用", "手术操作费", False, False, "手术相关操作"),
    ("麻醉费", "手术及材料费用", "麻醉操作费", False, False, "麻醉方式与监护"),
    ("卫生材料费", "手术及材料费用", "医用耗材", False, False, "高值与低值医用耗材"),
    ("床位费", "床位护理及其他", "床位费", False, False, "按实际住院天数核查"),
    ("护理费", "床位护理及其他", "护理费", False, False, "按实际住院天数核查"),
]

TCM_DISEASES_SEED = [
    ("楚雄州中医优势病种按病种付费通知（示范目录）", "2026.01版", date(2026, 1, 1), "地方医保局/卫健委（演示政策目录）", "IU29", "颈腰背疾病（项痹/腰痛）", 40.0, "纳入中医优势病种付费，中医适宜技术与中药饮片需规范开展"),
    ("楚雄州中医优势病种按病种付费通知（示范目录）", "2026.01版", date(2026, 1, 1), "地方医保局/卫健委（演示政策目录）", "BR23", "其他脑缺血性疾病（中风恢复期）", 40.0, "支持针灸推拿康复与中药辩证施治"),
    ("楚雄州中医优势病种按病种付费通知（示范目录）", "2026.01版", date(2026, 1, 1), "地方医保局/卫健委（演示政策目录）", "ET23", "慢性气道阻塞病（肺胀）", 40.0, "中西医结合治疗优势病种"),
    ("楚雄州中医优势病种按病种付费通知（示范目录）", "2026.01版", date(2026, 1, 1), "地方医保局/卫健委（演示政策目录）", "DT19", "中耳炎及上呼吸道感染（外感热病）", 40.0, "门急诊及住院中医药优势病种"),
    ("楚雄州中医优势病种按病种付费通知（示范目录）", "2026.01版", date(2026, 1, 1), "地方医保局/卫健委（演示政策目录）", "GZ19", "其他消化系统疾病（胃脘痛/痞满）", 40.0, "中药饮片与穴位贴敷适宜病种"),
]

DRG_30_MAPPINGS_SEED = [
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "BR13", "脑卒中，伴并发症或合并症", "BR13", "脑卒中，伴一般并发症或合并症（3.0细分）", 1.04, False, "3.0版细化重症与一般合并症权重梯度，需确保诊断编码准确"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "BR23", "其他脑缺血性疾病，伴并发症或合并症", "BR23", "脑缺血性疾病，伴合并症（3.0）", 0.97, False, "权重小幅回调，住院日与辅助用药控费压力上升"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "BY11", "颅脑损伤，伴严重并发症或合并症", "BY11", "颅脑损伤，伴严重并发症（3.0）", 1.08, True, "需核对手术操作编码与重症监护记录"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "ES33", "呼吸系统感染炎症，伴并发症或合并症", "ES33", "下呼吸道感染，伴合并症（3.0）", 0.96, False, "抗菌药物使用与住院日为核心控费指标"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "ET23", "慢性气道阻塞病，伴并发症或合并症", "ET23", "慢性阻塞性肺疾病，伴合并症（3.0）", 1.02, False, "中医特色优势病种上浮政策需同步核对"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "FR23", "心力衰竭、休克，伴并发症或合并症", "FR23", "心力衰竭，伴合并症（3.0）", 1.05, False, "权重上调，关注重症拆分条件"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "GE19", "伴穿孔、化脓、坏疽等阑尾切除术", "GE19", "复杂阑尾切除术（3.0）", 1.06, True, "必须具备完整主手术编码，否则无法可靠模拟3.0手术组"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "GF35", "腹股沟疝及股疝手术，不伴并发症或合并症", "GF35", "腹股沟疝手术，无合并症（3.0）", 0.94, True, "手术耗材占比敏感，需校验手术编码"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "MC19", "阴茎及泌尿生殖系统手术", "MC19", "泌尿外科手术组（3.0调整）", 0.93, True, "外二科耗材占比偏高，3.0下盈亏承压明显"),
    ("CHS-DRG 2.0", "CHS-DRG 3.0", date(2027, 1, 1), "国家医疗保障按病组（DRG）付费3.0版分组方案（演示对照）", "IU29", "颈腰背疾病", "IU29", "脊柱及颈腰背疾病（3.0）", 1.03, False, "疼痛科核心病种，契合中医适宜技术优势"),
]

# Realistic DRG templates per inpatient department
DEPT_DRG_TEMPLATES = {
    "内一科": [
        ("BR13", "脑卒中，伴并发症或合并症", "I63.900", "脑梗死", None, None, 1.38, 9200, 10),
        ("BR23", "其他脑缺血性疾病，伴并发症或合并症", "I67.800", "脑缺血", None, None, 0.95, 6300, 8),
        ("FR23", "心力衰竭、休克，伴并发症或合并症", "I50.900", "心力衰竭", None, None, 1.26, 8400, 9),
    ],
    "内二科": [
        ("ES33", "呼吸系统感染炎症，伴并发症或合并症", "J18.900", "肺炎", None, None, 0.92, 6100, 8),
        ("ET23", "慢性气道阻塞病，伴并发症或合并症", "J44.100", "慢性阻塞性肺病伴急性加重", None, None, 1.08, 7200, 9),
        ("GZ19", "其他消化系统疾病", "K29.500", "慢性胃炎", None, None, 0.68, 4500, 6),
    ],
    "外一科": [
        ("GE19", "伴穿孔、化脓、坏疽等阑尾切除术", "K35.200", "急性阑尾炎伴穿孔", "47.0100", "腹腔镜下阑尾切除术", 1.45, 9600, 7),
        ("GF35", "腹股沟疝及股疝手术，不伴并发症或合并症", "K40.900", "腹股沟疝", "53.0001", "腹股沟疝无张力修补术", 1.12, 7400, 5),
    ],
    "外二科": [
        ("MC19", "阴茎及泌尿生殖系统手术", "N20.000", "肾结石/泌尿系手术", "56.0001", "输尿管镜钬激光碎石术", 1.32, 8800, 6),
        ("LU19", "肾及尿路感染", "N39.000", "泌尿道感染", None, None, 0.76, 5050, 6),
    ],
    "外三科": [
        ("BY11", "颅脑损伤，伴严重并发症或合并症", "S06.500", "创伤性硬膜下出血", "01.3100", "硬膜下血肿钻孔引流术", 2.35, 15600, 14),
        ("IE33", "除股骨以外的下肢骨手术，伴并发症或合并症", "S82.200", "胫腓骨骨折", "79.3600", "胫骨骨折切开复位内固定术", 1.85, 12300, 11),
    ],
    "妇产科": [
        ("NB13", "女性生殖系统重建手术，伴并发症或合并症", "N81.100", "盆腔器官脱垂", "70.5001", "阴道前后壁修补术", 1.24, 8200, 7),
        ("NS19", "女性生殖系统感染", "N73.900", "盆腔炎性疾病", None, None, 0.72, 4800, 6),
    ],
    "五官科": [
        ("DT19", "中耳炎及上呼吸道感染", "H66.900", "化脓性中耳炎", None, None, 0.65, 4300, 5),
        ("DF29", "鼻腔、鼻窦手术", "J32.900", "慢性鼻窦炎", "22.6300", "鼻内镜下鼻窦开放术", 1.18, 7800, 6),
    ],
    "小儿科": [
        ("ES35", "呼吸系统感染炎症，不伴并发症或合并症", "J20.900", "小儿急性支气管炎", None, None, 0.58, 3850, 5),
        ("GW19", "食管炎、胃肠炎", "A09.900", "小儿急性胃肠炎", None, None, 0.52, 3450, 4),
    ],
    "疼痛科": [
        ("IU29", "颈腰背疾病", "M51.200", "腰椎间盘突出症", None, None, 0.88, 5850, 8),
        ("IZ29", "骨骼、肌肉、肌腱、结缔组织的其他疾病", "M79.100", "肌筋膜炎", None, None, 0.74, 4900, 7),
    ],
}


def ensure_base_seed(db: Session) -> dict[str, Department]:
    """Ensure hospital settings, 14 departments, 5 RBAC users, indicators, mappings, and policies exist."""
    if not db.query(Hospital).first():
        db.add(Hospital(
            name="本院",
            hospital_level="二级中医综合医院",
            default_period="month",
            attention_threshold_pct=10.0,
            anomaly_threshold_pct=20.0,
            consecutive_decline_periods=2,
            tcm_reimbursement_target_pct=40.0,
        ))

    dept_map: dict[str, Department] = {}
    for code, name, cat, has_inp, has_drg, beds in DEPARTMENTS_SEED:
        dept = db.query(Department).filter(Department.name == name).first()
        if not dept:
            dept = Department(
                code=code, name=name, category=cat,
                has_inpatient=has_inp, has_drg=has_drg, open_beds=beds, is_active=True,
            )
            db.add(dept)
            db.flush()
        dept_map[name] = dept

    # Seed 5 RBAC accounts (manual login required; never exposed in frontend UI)
    w2_id = dept_map["外二科"].id
    users_seed = [
        ("1", "系统管理员", "88888888", "super_admin", None),
        ("admin", "系统管理员", "Admin@2026", "super_admin", None),
        ("dean", "医院院长", "Dean@2026", "dean", None),
        ("ops", "运营主管", "Ops@2026", "ops_manager", None),
        ("director_w2", "外二科主任", "Dept@2026", "dept_director", w2_id),
        ("auditor", "医保病案核查员", "Audit@2026", "compliance_auditor", None),
    ]
    for uname, fname, pwd, role, did in users_seed:
        if not db.query(User).filter(User.username == uname).first():
            db.add(User(
                username=uname,
                full_name=fname,
                password_hash=hash_password(pwd),
                role=role,
                department_id=did,
                is_active=True,
            ))

    for row in INDICATORS_SEED:
        if not db.query(IndicatorDefinition).filter(IndicatorDefinition.code == row[0]).first():
            db.add(IndicatorDefinition(
                code=row[0], name=row[1], dimension=row[2], unit=row[3],
                business_definition=row[4], formula=row[5], period_type=row[6],
                data_source=row[7], owner_department=row[8], polarity=row[9],
                validation_rule=row[10], version="v1.0", is_visible=True,
            ))

    for raw_name, std_name, notes in ALIAS_MAPPINGS_SEED:
        if not db.query(DepartmentAliasMapping).filter(DepartmentAliasMapping.raw_name == raw_name).first():
            db.add(DepartmentAliasMapping(raw_name=raw_name, standard_name=std_name, notes=notes, is_active=True))

    for raw_subj, std_cat, sub_cat, is_tcm, is_abx, notes in FEE_MAPPINGS_SEED:
        if not db.query(FeeCategoryMapping).filter(FeeCategoryMapping.raw_subject == raw_subj).first():
            db.add(FeeCategoryMapping(
                raw_subject=raw_subj, standard_category=std_cat, sub_category=sub_cat,
                is_tcm=is_tcm, is_antibiotic=is_abx, notes=notes,
            ))

    if db.query(TcmAdvantageDisease).count() == 0:
        for row in TCM_DISEASES_SEED:
            db.add(TcmAdvantageDisease(
                policy_name=row[0], policy_version=row[1], effective_date=row[2],
                source_org=row[3], drg_code=row[4], disease_name=row[5],
                tcm_ratio_target_pct=row[6], notes=row[7],
            ))

    if db.query(DrgVersionMapping).count() == 0:
        for row in DRG_30_MAPPINGS_SEED:
            db.add(DrgVersionMapping(
                from_version=row[0], to_version=row[1], effective_date=row[2],
                policy_source=row[3], old_drg_code=row[4], old_drg_name=row[5],
                new_drg_code=row[6], new_drg_name=row[7], weight_change_ratio=row[8],
                requires_surgery_check=row[9], rule_note=row[10],
            ))

    db.commit()
    return dept_map


def seed_demo_data(db: Session, reset: bool = False) -> dict:
    """Populate 13 months of daily ops data + ~180 CHS-DRG cases + fee details (all marked DEMO)."""
    dept_map = ensure_base_seed(db)

    existing_demo = db.query(DataBatch).filter(DataBatch.is_demo == True).first()  # noqa: E712
    if existing_demo and not reset:
        return {"status": "already_seeded", "batch_code": existing_demo.batch_code}

    if reset:
        demo_batches = db.query(DataBatch).filter(DataBatch.is_demo == True).all()  # noqa: E712
        for b in demo_batches:
            db.delete(b)
        db.commit()

    rng = random.Random(20260401)

    batch = DataBatch(
        batch_code="DEMO-202511-202611",
        source_type="demo",
        filename="内置高仿真二级中医综合医院模拟数据集（DEMO）",
        status="completed",
        record_count=0,
        quality_status="warning",
        uploaded_by="system",
        is_demo=True,
    )
    db.add(batch)
    db.flush()

    # 1. Generate 13 months of daily operational data (2025-11-01 to 2026-11-30)
    start_d = date(2025, 11, 1)
    end_d = date(2026, 11, 30)
    cur = start_d
    ops_rows: list[DailyOperationalRecord] = []
    quality_rows: list[DataQualityRecord] = []

    dept_base_visits = {
        "内一科": 52, "内二科": 48, "外一科": 34, "外二科": 28, "外三科": 26,
        "妇产科": 36, "五官科": 32, "小儿科": 46, "疼痛科": 35,
        "中医门诊": 68, "治未病科": 24, "口腔科": 30, "皮肤科": 28, "急诊科": 58,
    }

    while cur <= end_d:
        is_weekend = cur.weekday() >= 5
        month_key = (cur.year, cur.month)
        # Seasonal wave
        season = 1.0 + 0.08 * (1 if cur.month in (11, 12, 1, 2) else (-0.4 if cur.month in (6, 7) else 0.1))

        for dept_name, dept in dept_map.items():
            base_v = dept_base_visits[dept_name]
            wk_factor = 0.68 if (is_weekend and dept_name != "急诊科") else 1.0

            # Intentional anomaly #1: 内一科 consecutive 2-month outpatient decline in 2026-10 & 2026-11
            trend_mod = 1.0
            if dept_name == "内一科" and month_key == (2026, 10):
                trend_mod = 0.84
            elif dept_name == "内一科" and month_key == (2026, 11):
                trend_mod = 0.72

            # Intentional anomaly #2: 五官科 missing/suspect data on 2026-09-15..17
            if dept_name == "五官科" and cur in (date(2026, 9, 15), date(2026, 9, 16), date(2026, 9, 17)):
                ops_rows.append(DailyOperationalRecord(
                    record_date=cur,
                    department_id=dept.id,
                    batch_id=batch.id,
                    outpatient_visits=None,
                    discharges=None,
                    surgeries=0,
                    open_bed_days=float(dept.open_beds),
                    occupied_bed_days=None,
                    medical_revenue=None,
                    medical_expense=None,
                    consumables_expense=None,
                    is_suspect=True,
                    suspect_reason="当日五官科上报数据缺失（预设质检样例）",
                ))
                quality_rows.append(DataQualityRecord(
                    batch_id=batch.id,
                    check_type="missing",
                    severity="error",
                    target_table="daily_operational_records",
                    target_ref=f"五官科/{cur.isoformat()}",
                    message=f"{cur.isoformat()} 五官科门诊人次、占用床日及收支数据缺失，已标记为数据存疑。",
                ))
                continue

            visits = max(1, int(round(base_v * wk_factor * season * trend_mod * rng.uniform(0.88, 1.12))))
            if dept.has_inpatient:
                occ_rate = rng.uniform(0.76, 0.92) * (0.85 if trend_mod < 0.8 else 1.0)
                open_bd = float(dept.open_beds)
                occ_bd = round(open_bd * occ_rate, 2)
                discharges = max(0, int(round(occ_bd / rng.uniform(6.2, 8.8))))
                surg_rate = 0.55 if dept_name in ("外一科", "外二科", "外三科", "妇产科", "五官科") else 0.05
                surgeries = int(round(discharges * surg_rate * rng.uniform(0.7, 1.3)))
                rev = round(visits * rng.uniform(190, 260) + occ_bd * rng.uniform(860, 1280), 2)
                exp = round(rev * rng.uniform(0.82, 0.94), 2)
                cons_ratio = 0.22 if dept_name in ("外一科", "外二科", "外三科") else 0.09
                # Intentional anomaly #3: 外二科 consumables spike in 2026-11
                if dept_name == "外二科" and month_key == (2026, 11):
                    cons_ratio = 0.34
                    exp = round(rev * 0.98, 2)
                cons = round(exp * cons_ratio * rng.uniform(0.92, 1.08), 2)
            else:
                open_bd = 0.0
                occ_bd = 0.0
                discharges = 0
                surgeries = int(round(visits * 0.04)) if dept_name in ("口腔科", "急诊科") else 0
                rev = round(visits * rng.uniform(165, 240), 2)
                exp = round(rev * rng.uniform(0.74, 0.86), 2)
                cons = round(exp * rng.uniform(0.06, 0.11), 2)

            ops_rows.append(DailyOperationalRecord(
                record_date=cur,
                department_id=dept.id,
                batch_id=batch.id,
                outpatient_visits=visits,
                discharges=discharges,
                surgeries=surgeries,
                open_bed_days=open_bd,
                occupied_bed_days=occ_bd,
                medical_revenue=rev,
                medical_expense=exp,
                consumables_expense=cons,
                is_suspect=False,
            ))
        cur += timedelta(days=1)

    db.bulk_save_objects(ops_rows)

    # 2. Generate ~180 de-identified CHS-DRG cases + granular CaseFeeDetails (2026-06 to 2026-11)
    drg_cases: list[DrgCase] = []
    fee_details: list[CaseFeeDetail] = []
    physicians_by_dept = {
        name: [f"{name[:2]}医师A", f"{name[:2]}医师B", f"{name[:2]}医师C"]
        for name in DEPT_DRG_TEMPLATES
    }
    ins_types = ["城乡居民医保", "城镇职工医保", "异地居民医保"]

    case_seq = 1
    months_for_drg = [(2026, 6), (2026, 7), (2026, 8), (2026, 9), (2026, 10), (2026, 11)]
    for yr, mo in months_for_drg:
        for dept_name, templates in DEPT_DRG_TEMPLATES.items():
            dept = dept_map[dept_name]
            for idx in range(3):  # 3 cases per dept per month -> 162 cases
                tpl = templates[idx % len(templates)]
                drg_code, drg_name, diag_code, diag_name, surg_code, surg_name, weight, std_pay, base_los = tpl
                case_no = f"BA{yr}{mo:02d}{case_seq:04d}"
                case_seq += 1

                phys = physicians_by_dept[dept_name][idx % 3]
                ins = ins_types[case_seq % 3]
                is_non_local = ins == "异地居民医保"
                gender = "男" if case_seq % 2 == 0 else "女"
                age = rng.randint(18, 78) if dept_name != "小儿科" else rng.randint(1, 12)
                los = max(2, int(round(base_los * rng.uniform(0.7, 1.35))))
                admit_d = date(yr, mo, min(20, rng.randint(1, 20)))
                disch_d = admit_d + timedelta(days=los)
                if disch_d.month != mo:
                    disch_d = date(yr, mo, 28)
                    admit_d = disch_d - timedelta(days=min(los, 20))
                    los = max(1, (disch_d - admit_d).days)

                # Make 外二科 & 外三科 intentionally have higher loss ratio in 2026-10 & 2026-11
                cost_mult = rng.uniform(0.80, 1.15)
                if dept_name in ("外二科", "外三科") and mo in (10, 11):
                    cost_mult = rng.uniform(1.08, 1.34)
                elif dept_name == "疼痛科":
                    cost_mult = rng.uniform(0.76, 0.98)

                total_cost = round(std_pay * cost_mult, 2)
                rate = round(std_pay / weight, 2)
                drg_payable = round(std_pay * rng.uniform(0.96, 1.03), 2)
                profit_loss = round(drg_payable - total_cost, 2)
                surplus_ratio = round((profit_loss / drg_payable) * 100.0, 2) if drg_payable else 0.0
                reimb_ratio = round(rng.uniform(58.0, 78.0), 2)
                pooled = round(total_cost * (reimb_ratio / 100.0) * 0.9, 2)
                major = round(total_cost * (reimb_ratio / 100.0) * 0.1, 2)

                # Fee structure breakdown
                is_surgical = surg_code is not None
                tcm_heavy = dept_name in ("疼痛科", "内一科", "内二科", "小儿科")
                drug_w = rng.uniform(0.18, 0.30)
                tcm_herb_w = rng.uniform(0.12, 0.22) if tcm_heavy else rng.uniform(0.03, 0.08)
                tcm_tech_w = rng.uniform(0.10, 0.18) if tcm_heavy else rng.uniform(0.02, 0.06)
                exam_w = rng.uniform(0.14, 0.24)
                cons_w = rng.uniform(0.22, 0.36) if is_surgical else rng.uniform(0.04, 0.10)
                surg_w = rng.uniform(0.14, 0.20) if is_surgical else 0.0
                abx_w = rng.uniform(0.06, 0.14) if (is_surgical or drg_code in ("ES33", "ET23", "LU19")) else rng.uniform(0.01, 0.04)

                # Normalize proportions to sum to ~1.0
                bed_w = 0.08
                raw_sum = drug_w + tcm_herb_w + tcm_tech_w + exam_w + cons_w + surg_w + abx_w + bed_w
                scale = 1.0 / raw_sum

                amt_west = round(total_cost * drug_w * scale, 2)
                amt_abx = round(total_cost * abx_w * scale, 2)
                amt_tcm_herb = round(total_cost * tcm_herb_w * scale, 2)
                amt_tcm_tech = round(total_cost * tcm_tech_w * scale, 2)
                amt_exam = round(total_cost * exam_w * scale, 2)
                amt_cons = round(total_cost * cons_w * scale, 2)
                amt_surg = round(total_cost * surg_w * scale, 2)
                amt_bed = round(max(100.0, total_cost - (amt_west + amt_abx + amt_tcm_herb + amt_tcm_tech + amt_exam + amt_cons + amt_surg)), 2)

                drug_ratio = round(((amt_west + amt_abx + amt_tcm_herb) / total_cost) * 100.0, 2)
                exam_ratio = round((amt_exam / total_cost) * 100.0, 2)
                cons_ratio = round((amt_cons / total_cost) * 100.0, 2)
                med_rev_ratio = round(((amt_tcm_tech + amt_surg + amt_bed) / total_cost) * 100.0, 2)

                # Inject deliberate compliance test cases for 5-reasonableness verification
                homepage_issue = None
                coding_issue = None
                if case_seq in (12, 48, 95):
                    coding_issue = "主要诊断与次要并发症编码顺序存疑（演示核查项）"
                if case_seq in (25, 72):
                    homepage_issue = "病案首页离院方式或手术切口等级缺失（演示核查项）"

                # Inject one short-term readmission pair (same gender + age + dept within 10 days)
                if case_seq == 150:
                    admit_d = date(2026, 11, 2)
                    disch_d = date(2026, 11, 7)
                    los = 5
                    gender = "男"
                    age = 66
                elif case_seq == 151:
                    admit_d = date(2026, 11, 14)
                    disch_d = date(2026, 11, 19)
                    los = 5
                    gender = "男"
                    age = 66

                drg_cases.append(DrgCase(
                    batch_id=batch.id,
                    department_id=dept.id,
                    case_no=case_no,
                    physician_name=phys,
                    admission_count_raw=rng.randint(1, 5),
                    admission_count_cleaned=2 if case_seq in (150, 151) else 1,
                    insurance_type=ins,
                    settlement_date=disch_d,
                    discharge_way="医嘱离院",
                    gender=gender,
                    age=age,
                    admit_date=admit_d,
                    discharge_date=disch_d,
                    main_diag_code=diag_code,
                    main_diag_name=diag_name,
                    other_diags="I10.x00 原发性高血压" if case_seq % 3 == 0 else None,
                    pathology_diag=None,
                    surgery_code=surg_code,
                    surgery_name=surg_name,
                    los_days=los,
                    total_cost=total_cost,
                    pooled_fund=pooled,
                    major_illness_fund=major,
                    reimbursement_ratio=reimb_ratio,
                    drg_code=drg_code,
                    drg_name=drg_name,
                    weight=weight,
                    rate=rate,
                    drg_payable=drg_payable,
                    drg_standard=float(std_pay),
                    profit_loss=profit_loss,
                    surplus_ratio=surplus_ratio,
                    settlement_method="DRG结算",
                    is_non_local=is_non_local,
                    medical_rev_ratio=med_rev_ratio,
                    exam_ratio=exam_ratio,
                    drug_ratio=drug_ratio,
                    consumable_ratio=cons_ratio,
                    homepage_issue=homepage_issue,
                    coding_issue=coding_issue,
                    is_demo=True,
                ))

                # Build itemized CaseFeeDetail lines for this case
                items = [
                    ("西药费", "药品费用", "主病治疗药物", "基础治疗注射液/口服药", "支/盒", round(amt_west / max(1, los), 2), float(los), amt_west, False, False),
                    ("抗菌药物费", "药品费用", "抗菌药物", "头孢类抗菌药物", "瓶", round(amt_abx / max(1, min(los, 5)), 2), float(min(los, 5)), amt_abx, False, True),
                    ("中药饮片费", "药品费用", "中药饮片", "辨证中药饮片汤剂", "剂", round(amt_tcm_herb * 0.65 / max(1, los), 2), float(los), round(amt_tcm_herb * 0.65, 2), True, False),
                    ("中成药费", "药品费用", "中成药", "院内常用中成药", "盒", round(amt_tcm_herb * 0.35 / 2, 2), 2.0, round(amt_tcm_herb * 0.35, 2), True, False),
                    ("中医治疗费", "治疗费用", "中医适宜技术", "针灸/穴位贴敷/推拿治疗", "次", round(amt_tcm_tech / max(1, los), 2), float(los), amt_tcm_tech, True, False),
                    ("检验费", "检查检验费用", "临床检验", "血常规+肝肾功+凝血全套", "项", round(amt_exam * 0.55 / 2, 2), 2.0, round(amt_exam * 0.55, 2), False, False),
                    ("检查费", "检查检验费用", "影像及辅助检查", "CT平扫/彩色多普勒超声", "次", round(amt_exam * 0.45, 2), 1.0, round(amt_exam * 0.45, 2), False, False),
                    ("卫生材料费", "手术及材料费用", "医用耗材", "一次性医用导管及耗材包", "套", round(amt_cons / 2, 2), 2.0, amt_cons, False, False),
                    ("床位费", "床位护理及其他", "床位费", "普通住院床位及分级护理", "日", round(amt_bed / max(1, los), 2), float(los), amt_bed, False, False),
                ]
                if is_surgical and amt_surg > 0:
                    items.append(("手术费", "手术及材料费用", "手术操作费", f"{surg_name}", "台", round(amt_surg * 0.7, 2), 1.0, round(amt_surg * 0.7, 2), False, False))
                    items.append(("麻醉费", "手术及材料费用", "麻醉操作费", "椎管内/全身麻醉及术后监护", "次", round(amt_surg * 0.3, 2), 1.0, round(amt_surg * 0.3, 2), False, False))

                # Inject deliberate 5-reasonableness anomalies on specific cases
                if case_seq in (20, 60, 120):
                    # Duplicate billing of identical exam on same day
                    items.append(("检查费", "检查检验费用", "影像及辅助检查", "CT平扫/彩色多普勒超声", "次", round(amt_exam * 0.45, 2), 1.0, round(amt_exam * 0.45, 2), False, False))
                if case_seq in (35, 110):
                    # Bed fee quantity exceeds actual LOS days
                    items.append(("床位费", "床位护理及其他", "床位费", "超天数床位计费（演示异常）", "日", 60.0, float(los + 3), round(60.0 * (los + 3), 2), False, False))
                if case_seq in (42, 130) and not is_surgical:
                    # Surgical consumable billed on non-surgical case
                    items.append(("卫生材料费", "手术及材料费用", "医用耗材", "一次性手术吻合器耗材（无手术编码演示）", "套", 1280.0, 1.0, 1280.0, False, False))

                for subj, std_c, sub_c, iname, spec, uprice, qty, amt, is_tcm, is_abx in items:
                    if amt <= 0:
                        continue
                    fee_details.append(CaseFeeDetail(
                        batch_id=batch.id,
                        department_id=dept.id,
                        case_no=case_no,
                        financial_subject=subj,
                        standard_category=std_c,
                        sub_category=sub_c,
                        item_name=iname,
                        spec=spec,
                        unit_price=uprice,
                        quantity=qty,
                        amount=amt,
                        order_date=admit_d,
                        is_tcm_item=is_tcm,
                        is_antibiotic=is_abx,
                    ))

    db.bulk_save_objects(drg_cases)
    db.bulk_save_objects(fee_details)
    db.bulk_save_objects(quality_rows)

    batch.record_count = len(ops_rows) + len(drg_cases) + len(fee_details)
    batch.quality_summary_json = json.dumps({
        "daily_ops_records": len(ops_rows),
        "drg_cases": len(drg_cases),
        "fee_detail_lines": len(fee_details),
        "quality_issues": len(quality_rows),
        "is_demo": True,
        "notice": "所有模拟数据均标注 DEMO，仅用于功能与逻辑验证，不得用于真实医院决策。",
    }, ensure_ascii=False)
    db.commit()

    return {
        "status": "seeded",
        "batch_code": batch.batch_code,
        "daily_ops_records": len(ops_rows),
        "drg_cases": len(drg_cases),
        "fee_detail_lines": len(fee_details),
        "quality_issues": len(quality_rows),
    }
