import io
import json
import re
from datetime import date, datetime
from typing import Any

import openpyxl
import pandas as pd
from openpyxl.styles import Font, PatternFill
from sqlalchemy.orm import Session

from app.models.tables import (
    CaseFeeDetail,
    DailyOperationalRecord,
    DataBatch,
    DataQualityRecord,
    Department,
    DepartmentAliasMapping,
    DrgCase,
    FeeCategoryMapping,
)

TEMPLATE_COLUMNS = {
    "ops": [
        ("record_date", "统计日期"),
        ("department", "科室"),
        ("outpatient_visits", "门诊人次"),
        ("discharges", "出院人数"),
        ("surgeries", "手术台次"),
        ("open_bed_days", "实际开放床日"),
        ("occupied_bed_days", "实际占用床日"),
        ("medical_revenue", "医疗收入(元)"),
        ("medical_expense", "医疗支出(元)"),
        ("consumables_expense", "耗材支出(元)"),
    ],
    "drg": [
        ("department", "科室"),
        ("case_no", "病案号"),
        ("physician_name", "住院医师"),
        ("admission_count_raw", "住院次数"),
        ("insurance_type", "险种"),
        ("settlement_date", "结算时间"),
        ("discharge_way", "离院方式"),
        ("gender", "性别"),
        ("age", "年龄"),
        ("admit_date", "入院时间"),
        ("discharge_date", "出院时间"),
        ("main_diag_code", "主要诊断"),
        ("main_diag_name", "主要诊断名称"),
        ("other_diags", "其他诊断"),
        ("pathology_diag", "病理诊断"),
        ("surgery_code", "手术编码"),
        ("surgery_name", "手术名称"),
        ("los_days", "住院天数"),
        ("total_cost", "总费用"),
        ("pooled_fund", "统筹基金"),
        ("major_illness_fund", "大病保险"),
        ("reimbursement_ratio", "报销比例"),
        ("drg_code", "DRG组代码"),
        ("drg_name", "DRG组名称"),
        ("weight", "权重"),
        ("rate", "费率"),
        ("drg_payable", "DRG可拨付"),
        ("drg_standard", "DRG拨付标准"),
        ("profit_loss", "个人盈亏"),
        ("surplus_ratio", "结余比"),
        ("settlement_method", "结算方式"),
        ("is_non_local", "异地标识"),
        ("medical_rev_ratio", "医疗收入占比"),
        ("exam_ratio", "检查费用占比"),
        ("drug_ratio", "药品费用占比"),
        ("consumable_ratio", "耗材费用占比"),
        ("homepage_issue", "首页问题"),
        ("coding_issue", "编码问题"),
    ],
    "fee": [
        ("department", "执行科室"),
        ("case_no", "病案号"),
        ("financial_subject", "财务科目"),
        ("item_name", "项目名称"),
        ("spec", "规格"),
        ("unit_price", "单价"),
        ("quantity", "数量"),
        ("amount", "金额"),
        ("order_date", "开单时间"),
    ],
}


def generate_excel_template(template_type: str) -> tuple[bytes, str]:
    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="0D7377", end_color="0D7377", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    if template_type == "ops":
        ws = wb.active
        ws.title = "经营汇总模板"
        headers = [label for _, label in TEMPLATE_COLUMNS["ops"]]
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
        ws.append(["2026-11-01", "外二科（泌尿外科）", 32, 4, 2, 38, 32.5, 42500.00, 36800.00, 9200.00])
        ws.append(["2026-11-01", "中医门诊", 65, 0, 0, 0, 0, 14200.00, 10800.00, 820.00])
        filename = "全院及科室经营汇总模板.xlsx"

    elif template_type == "drg":
        ws = wb.active
        ws.title = "CHS-DRG结算盈亏明细"
        headers = [label for _, label in TEMPLATE_COLUMNS["drg"]]
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
        ws.append([
            "外二科（泌尿外科）", "BA2026119001", "外二医师A", 2, "城乡居民医保", "2026-11-18",
            "医嘱离院", "男", 54, "2026-11-12", "2026-11-18", "N20.000", "肾结石",
            "I10.x00 原发性高血压", "", "56.0001", "输尿管镜钬激光碎石术", 6,
            9680.50, 6120.00, 480.00, 68.18, "MC19", "阴茎及泌尿生殖系统手术",
            1.32, 6666.67, 8800.00, 8800.00, -880.50, -10.01, "DRG结算", "否",
            28.50, 16.40, 22.10, 33.00, "", "",
        ])
        filename = "CHS-DRG预估结算盈亏明细模板.xlsx"

    elif template_type == "fee":
        # Multi-sheet template named by 病案号
        headers = [label for _, label in TEMPLATE_COLUMNS["fee"]]
        ws1 = wb.active
        ws1.title = "BA2026119001"
        ws1.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws1.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
        ws1.append(["外二科（泌尿外科）", "BA2026119001", "西药费", "基础补液及止痛药", "支", 120.00, 6, 720.00, "2026-11-12"])
        ws1.append(["外二科（泌尿外科）", "BA2026119001", "卫生材料费", "一次性输尿管导引鞘", "套", 2180.00, 1, 2180.00, "2026-11-13"])
        ws1.append(["外二科（泌尿外科）", "BA2026119001", "中药饮片费", "排石通淋中药汤剂", "剂", 68.00, 5, 340.00, "2026-11-14"])

        ws2 = wb.create_sheet(title="BA2026119002")
        ws2.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws2.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
        ws2.append(["疼痛科", "BA2026119002", "中医治疗费", "针灸推拿治疗", "次", 95.00, 7, 665.00, "2026-11-10"])
        filename = "单病种住院病人费用明细清单模板.xlsx"
    else:
        raise ValueError("不支持的模板类型")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), filename


_HEADER_KEYWORDS = (
    "科室", "病案", "日期", "年月", "年份", "月份", "收入", "支出", "费用",
    "drg", "人次", "出院", "床位", "诊断", "手术", "权重", "项目", "金额", "医师", "医保",
)
_FOOTER_PREFIXES = ("合计", "总计", "小计", "注：", "注:", "备注：", "备注:", "说明：", "说明:")


def _detect_header_row(raw_df: pd.DataFrame) -> int:
    """Detect real header row index (0-based) in sheets that have banner/title rows."""
    if raw_df.empty:
        return 0
    max_scan = min(12, len(raw_df))
    best_idx = 0
    best_score = -1e9
    for idx in range(max_scan):
        vals = [v for v in raw_df.iloc[idx].tolist() if pd.notna(v) and str(v).strip() != ""]
        if len(vals) < 2:
            continue
        strs = [str(v).strip() for v in vals]
        # Penalize pure numbers or long banner prose
        num_cnt = sum(1 for s in strs if re.fullmatch(r"-?\d+(?:\.\d+)?%?", s.replace(",", "")))
        long_cnt = sum(1 for s in strs if len(s) > 40)
        kw_hits = sum(1 for s in strs if any(kw in s.lower() for kw in _HEADER_KEYWORDS))
        score = len(strs) * 1.5 + kw_hits * 3.0 - num_cnt * 2.0 - long_cnt * 4.0
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _normalize_frame_from_raw(raw_df: pd.DataFrame) -> pd.DataFrame:
    if raw_df.empty:
        return pd.DataFrame()
    hdr_idx = _detect_header_row(raw_df)
    raw_cols = raw_df.iloc[hdr_idx].tolist()
    cols: list[str] = []
    seen: dict[str, int] = {}
    for i, c in enumerate(raw_cols):
        name = str(c).strip() if pd.notna(c) and str(c).strip() != "" else f"Unnamed: {i}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        cols.append(name)

    df = raw_df.iloc[hdr_idx + 1:].copy()
    df.columns = cols
    # Drop completely empty rows & trailing unnamed empty columns
    df = df.dropna(how="all")
    keep_cols = [c for c in df.columns if not (c.startswith("Unnamed:") and df[c].isna().all())]
    df = df[keep_cols] if keep_cols else df

    # Drop footer/summary rows like 合计 / 注：
    if not df.empty:
        first_col = df.columns[0]
        mask = ~df[first_col].astype(str).str.strip().str.startswith(_FOOTER_PREFIXES)
        df = df[mask]
    return df.reset_index(drop=True)


def _read_all_sheets(content: bytes, filename: str) -> list[tuple[str, pd.DataFrame]]:
    lower = filename.lower()
    if lower.endswith(".csv"):
        raw = pd.read_csv(io.BytesIO(content), header=None)
        return [("CSV", _normalize_frame_from_raw(raw))]
    xl = pd.ExcelFile(io.BytesIO(content))
    out: list[tuple[str, pd.DataFrame]] = []
    for sname in xl.sheet_names:
        try:
            raw = xl.parse(sname, header=None)
            df = _normalize_frame_from_raw(raw)
            if not df.empty:
                out.append((sname, df))
        except Exception:
            continue
    return out


def _read_uploaded_frames(
    content: bytes,
    filename: str,
    import_type: str,
    sheet_name: str | None = None,
) -> tuple[list[str], pd.DataFrame]:
    lower = filename.lower()
    if lower.endswith(".csv"):
        raw = pd.read_csv(io.BytesIO(content), header=None)
        return ["CSV"], _normalize_frame_from_raw(raw)

    xl = pd.ExcelFile(io.BytesIO(content))
    sheet_names = xl.sheet_names
    if sheet_name and sheet_name in sheet_names:
        raw = xl.parse(sheet_name, header=None)
        return sheet_names, _normalize_frame_from_raw(raw)

    if import_type == "fee" and len(sheet_names) > 1:
        frames = []
        for sname in sheet_names:
            sub = _normalize_frame_from_raw(xl.parse(sname, header=None))
            if sub.empty:
                continue
            if "病案号" not in sub.columns and "case_no" not in sub.columns:
                sub["病案号"] = sname
            frames.append(sub)
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        return sheet_names, df

    df = _normalize_frame_from_raw(xl.parse(sheet_names[0], header=None))
    return sheet_names, df


def inspect_upload_file(
    content: bytes,
    filename: str,
    import_type: str,
    sheet_name: str | None = None,
) -> dict[str, Any]:
    sheet_names, df = _read_uploaded_frames(content, filename, import_type, sheet_name=sheet_name)
    headers = [str(c).strip() for c in df.columns.tolist()]
    expected = TEMPLATE_COLUMNS.get(import_type, [])

    auto_mapping: dict[str, str] = {}
    for field_key, cn_label in expected:
        matched = None
        for h in headers:
            if h == cn_label or h == field_key or cn_label.replace("(元)", "") in h:
                matched = h
                break
        if matched:
            auto_mapping[field_key] = matched

    preview = df.head(5).fillna("").astype(str).to_dict(orient="records")
    return {
        "filename": filename,
        "import_type": import_type,
        "sheet_names": sheet_names,
        "total_rows": int(len(df)),
        "headers": headers,
        "expected_fields": [{"key": k, "label": lbl} for k, lbl in expected],
        "auto_mapping": auto_mapping,
        "preview_rows": preview,
    }


def _safe_str(val: Any, default: str | None = None) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    s = str(val).strip()
    if s == "" or s.lower() in ("nan", "none", "null", "nat"):
        return default
    return s


def _safe_float(val: Any, default: float | None = 0.0) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)) or str(val).strip() == "":
        return default
    try:
        return float(str(val).replace(",", "").replace("%", "").strip())
    except ValueError:
        return default


def _safe_int(val: Any, default: int | None = 0) -> int | None:
    f = _safe_float(val, None)
    return int(round(f)) if f is not None else default


def _safe_date(val: Any, fallback: date | None = None) -> date | None:
    if val is None or (isinstance(val, float) and pd.isna(val)) or str(val).strip() == "":
        return fallback
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    # Support "YYYY-MM" or "YYYY/MM" -> 1st of month
    m_ym = re.fullmatch(r"(\d{4})[-/年](\d{1,2})月?", s)
    if m_ym:
        try:
            return date(int(m_ym.group(1)), int(m_ym.group(2)), 1)
        except ValueError:
            return fallback
    # Support pure year "2025" or "2025年"
    m_y = re.fullmatch(r"(\d{4})(?:\.0)?年?", s)
    if m_y:
        yr = int(m_y.group(1))
        if 1990 <= yr <= 2100:
            return date(yr, 12, 31)
    try:
        return pd.to_datetime(s).date()
    except Exception:
        return fallback


def _unit_scale(col_name: str | None) -> float:
    """Convert 万元 columns to 元 automatically."""
    if not col_name:
        return 1.0
    if "万元" in col_name or "(万)" in col_name or "（万" in col_name:
        return 10000.0
    return 1.0


def commit_upload_file(
    db: Session,
    content: bytes,
    filename: str,
    import_type: str,
    column_mapping: dict[str, str],
    username: str,
    sheet_name: str | None = None,
) -> dict[str, Any]:
    sheet_names, df = _read_uploaded_frames(content, filename, import_type, sheet_name=sheet_name)
    df.columns = [str(c).strip() for c in df.columns]

    # Load configurable cleaning rules from DB
    alias_rows = db.query(DepartmentAliasMapping).filter(DepartmentAliasMapping.is_active == True).all()  # noqa: E712
    alias_dict = {r.raw_name.strip(): r.standard_name.strip() for r in alias_rows}
    all_depts = db.query(Department).all()
    dept_by_name = {d.name: d for d in all_depts}
    existing_codes = {d.code for d in all_depts}
    fee_map_rows = db.query(FeeCategoryMapping).all()
    fee_map_dict = {r.raw_subject.strip(): r for r in fee_map_rows}

    batch_code = f"IMP-{import_type.upper()}-{datetime.now().strftime('%Y%m%d%H%M%S%f')[:17]}"
    batch_fname = f"{filename} [{sheet_name}]" if sheet_name else filename
    batch = DataBatch(
        batch_code=batch_code,
        source_type=f"excel_{import_type}",
        filename=batch_fname,
        status="completed",
        record_count=0,
        quality_status="passed",
        uploaded_by=username,
        is_demo=False,
    )
    db.add(batch)
    db.flush()

    quality_issues: list[DataQualityRecord] = []
    inserted = 0
    cleaned_aliases = 0
    created_depts = 0

    def get_val(row: pd.Series, field_key: str) -> Any:
        col = column_mapping.get(field_key)
        if not col or col not in row.index:
            return None
        return row[col]

    def resolve_dept(raw_dept: Any, row_idx: int, allow_hospital_fallback: bool = False) -> Department | None:
        nonlocal cleaned_aliases, created_depts
        is_empty = raw_dept is None or (isinstance(raw_dept, float) and pd.isna(raw_dept)) or str(raw_dept).strip() == ""
        if is_empty:
            if allow_hospital_fallback:
                name = "全院汇总"
            else:
                quality_issues.append(DataQualityRecord(
                    batch_id=batch.id, check_type="missing", severity="error",
                    target_table=import_type, target_ref=f"第{row_idx + 2}行",
                    message="科室名称缺失，该记录已跳过。",
                ))
                return None
        else:
            name = str(raw_dept).strip()
        if name in alias_dict:
            name = alias_dict[name]
            cleaned_aliases += 1
        dept = dept_by_name.get(name)
        if not dept:
            # Auto-create unrecognized department so real hospital workbooks import without silent drops
            seq = len(existing_codes) + 1
            while f"AUTO_{seq:03d}" in existing_codes:
                seq += 1
            new_code = f"AUTO_{seq:03d}"
            existing_codes.add(new_code)
            dept = Department(
                code=new_code,
                name=name,
                category="inpatient",
                has_inpatient=True,
                has_drg=(name != "全院汇总"),
                open_beds=0 if name == "全院汇总" else 30,
                is_active=True,
            )
            db.add(dept)
            db.flush()
            dept_by_name[name] = dept
            created_depts += 1
            quality_issues.append(DataQualityRecord(
                batch_id=batch.id, check_type="logic_error", severity="info",
                target_table=import_type, target_ref=f"{name}",
                message=f"系统未预设科室「{name}」，已自动建档（{new_code}）并完成入库。",
            ))
        return dept

    if import_type == "ops":
        seen_keys: set[tuple[date, int]] = set()
        has_dept_col = bool(column_mapping.get("department") and column_mapping["department"] in df.columns)
        has_exp_col = bool(column_mapping.get("medical_expense") and column_mapping["medical_expense"] in df.columns)
        has_cons_col = bool(column_mapping.get("consumables_expense") and column_mapping["consumables_expense"] in df.columns)
        rev_scale = _unit_scale(column_mapping.get("medical_revenue"))
        exp_scale = _unit_scale(column_mapping.get("medical_expense"))
        cons_scale = _unit_scale(column_mapping.get("consumables_expense"))

        for idx, row in df.iterrows():
            dept = resolve_dept(get_val(row, "department"), idx, allow_hospital_fallback=not has_dept_col)
            rdate = _safe_date(get_val(row, "record_date"))
            if not dept or not rdate:
                if not rdate:
                    quality_issues.append(DataQualityRecord(
                        batch_id=batch.id, check_type="missing", severity="error",
                        target_table="daily_operational_records", target_ref=f"第{idx + 2}行",
                        message="统计日期缺失或格式无法解析。",
                    ))
                continue
            key = (rdate, dept.id)
            if key in seen_keys:
                quality_issues.append(DataQualityRecord(
                    batch_id=batch.id, check_type="duplicate", severity="warning",
                    target_table="daily_operational_records", target_ref=f"{dept.name}/{rdate.isoformat()}",
                    message="检测到重复统计日期+科室记录，已跳过重复行。",
                ))
                continue
            seen_keys.add(key)

            visits = _safe_int(get_val(row, "outpatient_visits"), None)
            disch = _safe_int(get_val(row, "discharges"), 0)
            surg = _safe_int(get_val(row, "surgeries"), 0)
            open_bd = _safe_float(get_val(row, "open_bed_days"), 0.0)
            occ_bd = _safe_float(get_val(row, "occupied_bed_days"), 0.0)
            rev_raw = _safe_float(get_val(row, "medical_revenue"), None)
            exp_raw = _safe_float(get_val(row, "medical_expense"), None if has_exp_col else 0.0)
            cons_raw = _safe_float(get_val(row, "consumables_expense"), None if has_cons_col else 0.0)
            rev = round(rev_raw * rev_scale, 2) if rev_raw is not None else None
            exp = round(exp_raw * exp_scale, 2) if exp_raw is not None else None
            cons = round(cons_raw * cons_scale, 2) if cons_raw is not None else None

            is_suspect = False
            reasons = []
            for label, num in [("门诊人次", visits), ("医疗收入", rev), ("医疗支出", exp), ("耗材支出", cons)]:
                if num is None:
                    is_suspect = True
                    reasons.append(f"{label}缺失")
                    quality_issues.append(DataQualityRecord(
                        batch_id=batch.id, check_type="missing", severity="error",
                        target_table="daily_operational_records", target_ref=f"{dept.name}/{rdate.isoformat()}",
                        message=f"{label}缺失，已标记为数据存疑。",
                    ))
                elif num < 0:
                    is_suspect = True
                    reasons.append(f"{label}为非法负数")
                    quality_issues.append(DataQualityRecord(
                        batch_id=batch.id, check_type="negative", severity="error",
                        target_table="daily_operational_records", target_ref=f"{dept.name}/{rdate.isoformat()}",
                        message=f"{label}出现非法负数（{num}），已标记为数据存疑。",
                    ))
            if exp is not None and cons is not None and cons > exp:
                is_suspect = True
                reasons.append("耗材支出大于医疗总支出")
                quality_issues.append(DataQualityRecord(
                    batch_id=batch.id, check_type="logic_error", severity="error",
                    target_table="daily_operational_records", target_ref=f"{dept.name}/{rdate.isoformat()}",
                    message="耗材支出大于同期医疗总支出，逻辑校验不通过。",
                ))

            db.add(DailyOperationalRecord(
                record_date=rdate, department_id=dept.id, batch_id=batch.id,
                outpatient_visits=visits, discharges=disch, surgeries=surg,
                open_bed_days=open_bd, occupied_bed_days=occ_bd,
                medical_revenue=rev, medical_expense=exp, consumables_expense=cons,
                is_suspect=is_suspect, suspect_reason="；".join(reasons) if reasons else None,
            ))
            inserted += 1

    elif import_type == "drg":
        # Dedup rule: identify same patient within period by (gender, age, admit_date)
        patient_admits: dict[tuple[str, int], set[date]] = {}
        parsed_rows = []
        seen_case_nos: set[str] = set()

        for idx, row in df.iterrows():
            dept = resolve_dept(get_val(row, "department"), idx)
            case_no = str(get_val(row, "case_no") or "").strip()
            if not dept or not case_no:
                continue
            if case_no in seen_case_nos:
                quality_issues.append(DataQualityRecord(
                    batch_id=batch.id, check_type="duplicate", severity="warning",
                    target_table="drg_cases", target_ref=case_no,
                    message=f"病案号 {case_no} 在本次文件中重复，已去重跳过。",
                ))
                continue
            seen_case_nos.add(case_no)
            gender = str(get_val(row, "gender") or "未知").strip()
            age = _safe_int(get_val(row, "age"), 0) or 0
            admit_d = _safe_date(get_val(row, "admit_date"), date.today())
            patient_admits.setdefault((gender, age), set()).add(admit_d)
            parsed_rows.append((idx, row, dept, case_no, gender, age, admit_d))

        drg_objects: list[DrgCase] = []
        drug_fee_col = next((c for c in df.columns if "药品费" in c), None)
        cons_fee_col = next((c for c in df.columns if "卫生材料费" in c or "耗材费" in c), None)
        exam_fee_col = next((c for c in df.columns if "检查检验费" in c or "检查费" in c), None)

        for idx, row, dept, case_no, gender, age, admit_d in parsed_rows:
            disch_d = _safe_date(get_val(row, "discharge_date"), admit_d)
            settle_d = _safe_date(get_val(row, "settlement_date"), disch_d)
            total_cost = round(_safe_float(get_val(row, "total_cost"), 0.0) or 0.0, 2)
            drg_standard = round(_safe_float(get_val(row, "drg_standard"), 0.0) or 0.0, 2)
            drg_payable_val = _safe_float(get_val(row, "drg_payable"), None)
            drg_payable = round(drg_payable_val if drg_payable_val is not None else drg_standard, 2)
            if drg_standard == 0.0 and drg_payable > 0.0:
                drg_standard = drg_payable
            profit_loss = round(_safe_float(get_val(row, "profit_loss"), drg_payable - total_cost) or 0.0, 2)
            surplus_ratio = round(_safe_float(get_val(row, "surplus_ratio"), (profit_loss / drg_payable * 100.0 if drg_payable else 0.0)) or 0.0, 2)

            drug_ratio = _safe_float(get_val(row, "drug_ratio"), None)
            if drug_ratio is None and drug_fee_col and total_cost > 0:
                drug_ratio = (_safe_float(row.get(drug_fee_col), 0.0) or 0.0) / total_cost * 100.0
            cons_ratio = _safe_float(get_val(row, "consumable_ratio"), None)
            if cons_ratio is None and cons_fee_col and total_cost > 0:
                cons_ratio = (_safe_float(row.get(cons_fee_col), 0.0) or 0.0) / total_cost * 100.0
            exam_ratio = _safe_float(get_val(row, "exam_ratio"), None)
            if exam_ratio is None and exam_fee_col and total_cost > 0:
                exam_ratio = (_safe_float(row.get(exam_fee_col), 0.0) or 0.0) / total_cost * 100.0

            if total_cost < 0:
                quality_issues.append(DataQualityRecord(
                    batch_id=batch.id, check_type="negative", severity="error",
                    target_table="drg_cases", target_ref=case_no,
                    message=f"病案号 {case_no} 总费用为负数（{total_cost}）。",
                ))

            drg_objects.append(DrgCase(
                batch_id=batch.id,
                department_id=dept.id,
                case_no=case_no,
                physician_name=str(get_val(row, "physician_name") or "未填医师").strip(),
                admission_count_raw=_safe_int(get_val(row, "admission_count_raw"), 1) or 1,
                admission_count_cleaned=len(patient_admits.get((gender, age), {admit_d})),
                insurance_type=str(get_val(row, "insurance_type") or "城乡居民医保").strip(),
                settlement_date=settle_d,
                discharge_way=str(get_val(row, "discharge_way") or "医嘱离院").strip(),
                gender=gender,
                age=age,
                admit_date=admit_d,
                discharge_date=disch_d,
                main_diag_code=str(get_val(row, "main_diag_code") or "").strip() or "UNKNOWN",
                main_diag_name=str(get_val(row, "main_diag_name") or "").strip() or "未填写",
                other_diags=_safe_str(get_val(row, "other_diags")),
                pathology_diag=_safe_str(get_val(row, "pathology_diag")),
                surgery_code=_safe_str(get_val(row, "surgery_code")),
                surgery_name=_safe_str(get_val(row, "surgery_name")),
                los_days=max(1, _safe_int(get_val(row, "los_days"), max(1, (disch_d - admit_d).days)) or 1),
                total_cost=total_cost,
                pooled_fund=round(_safe_float(get_val(row, "pooled_fund"), 0.0) or 0.0, 2),
                major_illness_fund=round(_safe_float(get_val(row, "major_illness_fund"), 0.0) or 0.0, 2),
                reimbursement_ratio=round(_safe_float(get_val(row, "reimbursement_ratio"), 0.0) or 0.0, 2),
                drg_code=str(get_val(row, "drg_code") or "UNGROUPED").strip(),
                drg_name=str(get_val(row, "drg_name") or "未分组").strip(),
                weight=round(_safe_float(get_val(row, "weight"), 1.0) or 1.0, 4),
                rate=round(_safe_float(get_val(row, "rate"), 0.0) or 0.0, 2),
                drg_payable=drg_payable,
                drg_standard=drg_standard,
                profit_loss=profit_loss,
                surplus_ratio=surplus_ratio,
                settlement_method=str(get_val(row, "settlement_method") or "DRG结算").strip(),
                is_non_local=str(get_val(row, "is_non_local") or "").strip() in ("是", "1", "true", "True", "异地"),
                medical_rev_ratio=round(_safe_float(get_val(row, "medical_rev_ratio"), 0.0) or 0.0, 2),
                exam_ratio=round(exam_ratio or 0.0, 2),
                drug_ratio=round(drug_ratio or 0.0, 2),
                consumable_ratio=round(cons_ratio or 0.0, 2),
                homepage_issue=_safe_str(get_val(row, "homepage_issue")),
                coding_issue=_safe_str(get_val(row, "coding_issue")),
                is_demo=False,
            ))
            inserted += 1
        if drg_objects:
            db.bulk_save_objects(drg_objects)
            db.flush()
            sync_daily_ops_from_drg_batch(db, batch.id)
            sync_drg_intel_from_drg_batch(db, batch.id)

    elif import_type == "fee":
        for idx, row in df.iterrows():
            dept = resolve_dept(get_val(row, "department"), idx)
            case_no = str(get_val(row, "case_no") or "").strip()
            if not dept or not case_no:
                continue
            subj = str(get_val(row, "financial_subject") or "其他费用").strip()
            mapped = fee_map_dict.get(subj)
            std_cat = mapped.standard_category if mapped else "未分类费用"
            sub_cat = mapped.sub_category if mapped else subj
            is_tcm = mapped.is_tcm if mapped else ("中药" in subj or "中医" in subj)
            is_abx = mapped.is_antibiotic if mapped else ("抗菌" in subj)
            if not mapped:
                quality_issues.append(DataQualityRecord(
                    batch_id=batch.id, check_type="logic_error", severity="info",
                    target_table="case_fee_details", target_ref=f"{case_no}/{subj}",
                    message=f"财务科目“{subj}”未在映射表中配置，暂归为“未分类费用”。",
                ))
            db.add(CaseFeeDetail(
                batch_id=batch.id,
                department_id=dept.id,
                case_no=case_no,
                financial_subject=subj,
                standard_category=std_cat,
                sub_category=sub_cat,
                item_name=str(get_val(row, "item_name") or subj).strip(),
                spec=str(get_val(row, "spec") or "").strip() or None,
                unit_price=round(_safe_float(get_val(row, "unit_price"), 0.0) or 0.0, 2),
                quantity=round(_safe_float(get_val(row, "quantity"), 1.0) or 1.0, 2),
                amount=round(_safe_float(get_val(row, "amount"), 0.0) or 0.0, 2),
                order_date=_safe_date(get_val(row, "order_date"), date.today()),
                is_tcm_item=is_tcm,
                is_antibiotic=is_abx,
            ))
            inserted += 1

    db.bulk_save_objects(quality_issues)
    error_cnt = sum(1 for q in quality_issues if q.severity == "error")
    warn_cnt = sum(1 for q in quality_issues if q.severity == "warning")
    batch.record_count = inserted
    batch.quality_status = "suspect" if error_cnt > 0 else ("warning" if warn_cnt > 0 else "passed")
    batch.quality_summary_json = json.dumps({
        "sheet_count": len(sheet_names),
        "sheet_name": sheet_name,
        "inserted_rows": inserted,
        "cleaned_department_aliases": cleaned_aliases,
        "created_departments": created_depts,
        "errors": error_cnt,
        "warnings": warn_cnt,
    }, ensure_ascii=False)
    db.commit()

    return {
        "batch_id": batch.id,
        "batch_code": batch.batch_code,
        "sheet_name": sheet_name,
        "inserted_rows": inserted,
        "cleaned_department_aliases": cleaned_aliases,
        "created_departments": created_depts,
        "quality_status": batch.quality_status,
        "error_count": error_cnt,
        "warning_count": warn_cnt,
    }


def sync_daily_ops_from_drg_batch(db: Session, batch_id: int) -> int:
    """Deterministically roll up DRG cases into daily_operational_records by (settlement_date, department_id)
    for any (date, dept) not already covered by an explicit ops upload, so cockpit/brief/anomaly/department
    pages work immediately even when a hospital only uploads a DRG settlement sheet.
    """
    cases = db.query(DrgCase).filter(DrgCase.batch_id == batch_id).all()
    if not cases:
        return 0

    existing_keys = {
        (r[0], r[1])
        for r in db.query(DailyOperationalRecord.record_date, DailyOperationalRecord.department_id).all()
    }
    dept_beds = {d.id: (d.open_beds or 30) for d in db.query(Department).all()}

    buckets: dict[tuple[date, int], dict[str, float | int]] = {}
    for c in cases:
        rdate = c.settlement_date or c.discharge_date
        if not rdate or (rdate, c.department_id) in existing_keys:
            continue
        b = buckets.setdefault(
            (rdate, c.department_id),
            {"discharges": 0, "surgeries": 0, "occ_bd": 0.0, "rev": 0.0, "exp": 0.0, "cons": 0.0},
        )
        b["discharges"] = int(b["discharges"]) + 1
        if c.surgery_code or c.surgery_name:
            b["surgeries"] = int(b["surgeries"]) + 1
        b["occ_bd"] = float(b["occ_bd"]) + float(c.los_days or 1)
        cost = float(c.total_cost or 0.0)
        payable = float(c.drg_payable or 0.0)
        b["rev"] = float(b["rev"]) + (payable if payable > 0 else cost)
        b["exp"] = float(b["exp"]) + cost
        b["cons"] = float(b["cons"]) + cost * float(c.consumable_ratio or 0.0) / 100.0

    ops_objs = [
        DailyOperationalRecord(
            record_date=rdate,
            department_id=dept_id,
            batch_id=batch_id,
            outpatient_visits=0,
            discharges=int(b["discharges"]),
            surgeries=int(b["surgeries"]),
            open_bed_days=float(max(dept_beds.get(dept_id, 30), float(b["occ_bd"]))),
            occupied_bed_days=round(float(b["occ_bd"]), 2),
            medical_revenue=round(float(b["rev"]), 2),
            medical_expense=round(float(b["exp"]), 2),
            consumables_expense=round(float(b["cons"]), 2),
            is_suspect=False,
            suspect_reason=None,
        )
        for (rdate, dept_id), b in sorted(buckets.items())
    ]
    if ops_objs:
        db.bulk_save_objects(ops_objs)
        db.flush()
    return len(ops_objs)


def sync_drg_intel_from_drg_batch(db: Session, batch_id: int) -> int:
    """Deterministically mirror imported DrgCase rows into drg_intel_* tables so DRG Intelligence
    Cockpit (/drg-intelligence) and DRG 2.0/3.0 Impact Simulation work immediately on real uploads.
    """
    from decimal import Decimal
    from app.modules.drg_intelligence.models import (
        DrgIntelCase,
        DrgIntelCaseGrouping,
        DrgIntelClinicalProfile,
        DrgIntelGroup,
        DrgIntelSettlement,
    )

    cases = db.query(DrgCase).filter(DrgCase.batch_id == batch_id).all()
    if not cases:
        return 0

    existing_case_nos = {r[0] for r in db.query(DrgIntelCase.case_no).all()}
    existing_groups = {
        g.drg_code: g
        for g in db.query(DrgIntelGroup).filter(DrgIntelGroup.drg_version == "CHS-DRG 2.0").all()
    }

    # 1. Ensure DrgIntelGroup exists for every drg_code
    for c in cases:
        code = (c.drg_code or "UNGROUPED").strip()
        if code not in existing_groups:
            grp = DrgIntelGroup(
                drg_code=code,
                drg_name=(c.drg_name or "未分组")[:160],
                drg_version="CHS-DRG 2.0",
                mdc_code=code[:2] if len(code) >= 2 else "ZZ",
                department_id=c.department_id,
                base_weight=float(c.weight or 1.0),
                benchmark_rate=Decimal(str(round(float(c.rate or 6650.0), 2))),
                benchmark_los=max(1, int(c.los_days or 7)),
                is_surgical=bool(c.surgery_code or c.surgery_name),
                is_active=True,
            )
            db.add(grp)
            db.flush()
            existing_groups[code] = grp

    # 2. Insert new DrgIntelCase + Grouping + Settlement + ClinicalProfile
    synced = 0
    for c in cases:
        if c.case_no in existing_case_nos:
            continue
        existing_case_nos.add(c.case_no)
        ref_d = c.settlement_date or c.discharge_date or date.today()
        ic = DrgIntelCase(
            case_uid=f"IMP-{c.case_no}",
            case_no=c.case_no,
            department_id=c.department_id,
            month_key=ref_d.strftime("%Y-%m"),
            admit_date=c.admit_date or ref_d,
            discharge_date=c.discharge_date or ref_d,
            los_days=max(1, int(c.los_days or 1)),
            gender=(c.gender or "未知")[:8],
            age=int(c.age or 0),
            physician_code=(c.physician_name or "未填医师")[:32],
            insurance_type=(c.insurance_type or "城乡居民医保")[:64],
            source_dataset=f"excel_drg_batch_{batch_id}",
            source_record_id=str(c.id),
            data_version="v1.0",
            is_demo=False,
        )
        db.add(ic)
        db.flush()

        code = (c.drg_code or "UNGROUPED").strip()
        grp = existing_groups[code]
        db.add(DrgIntelCaseGrouping(
            case_id=ic.id,
            drg_group_id=grp.id,
            drg_version="CHS-DRG 2.0",
            is_current=True,
            grouping_status="ungrouped" if code == "UNGROUPED" else "grouped",
            rule_version="import_v1.0",
        ))
        payable = Decimal(str(round(float(c.drg_payable or 0.0), 2)))
        cost = Decimal(str(round(float(c.total_cost or 0.0), 2)))
        bal = Decimal(str(round(float(c.profit_loss if c.profit_loss is not None else (payable - cost)), 2)))
        surplus_pct = round(float(bal / payable * 100), 2) if payable > 0 else None
        db.add(DrgIntelSettlement(
            case_id=ic.id,
            drg_payable=payable if payable > 0 else None,
            actual_total_cost=cost,
            drg_balance=bal,
            surplus_ratio_pct=surplus_pct,
            settlement_status="settled",
            calc_rule_version="import_v1.0",
            source_dataset=f"excel_drg_batch_{batch_id}",
            data_version="v1.0",
        ))
        db.add(DrgIntelClinicalProfile(
            case_id=ic.id,
            main_diag_code=(c.main_diag_code or "UNKNOWN")[:32],
            main_diag_name=(c.main_diag_name or "未填写")[:160],
            other_diags=c.other_diags,
            surgery_code=c.surgery_code[:64] if c.surgery_code else None,
            surgery_name=c.surgery_name[:160] if c.surgery_name else None,
            quality_data_complete=False,
            quality_eval_status="无法评价",
        ))
        synced += 1
    db.flush()
    return synced
