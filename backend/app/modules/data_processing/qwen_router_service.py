"""Qwen-powered smart data import router & semantic column mapper (with deterministic fallback)."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.core.config import settings
from app.modules.data_processing.excel_service import (
    TEMPLATE_COLUMNS,
    _read_all_sheets,
    _read_uploaded_frames,
    inspect_upload_file,
)

TARGET_META: dict[str, dict[str, str]] = {
    "ops": {
        "label": "经营日报",
        "table": "daily_operational_records",
        "route": "/departments",
        "desc": "全院/科室每日或月度经营汇总（统计日期、科室、门诊人次、出院人数、手术台次、床日、医疗收入/支出/耗材支出）",
    },
    "drg": {
        "label": "DRG 结算明细",
        "table": "drg_cases",
        "route": "/drg",
        "desc": "单病例 CHS-DRG 预估结算与盈亏明细（病案号、科室、住院医师、主要诊断、DRG组代码/名称、权重、费率、总费用、DRG可拨付、个人盈亏、结余比）",
    },
    "fee": {
        "label": "病例费用明细",
        "table": "case_fee_details",
        "route": "/drg-intelligence",
        "desc": "单病例逐项费用/医嘱收费清单（执行科室、病案号、财务科目、项目名称、规格、单价、数量、金额、开单时间）",
    },
}


def get_qwen_status() -> dict[str, Any]:
    configured = bool(settings.QWEN_API_KEY.strip() and settings.QWEN_BASE_URL.strip())
    return {
        "configured": configured,
        "model": settings.QWEN_MODEL if configured else "",
        "base_url": settings.QWEN_BASE_URL if configured else "",
    }


_EXTRA_SYNONYMS: dict[str, dict[str, tuple[str, ...]]] = {
    "ops": {
        "record_date": ("统计日期", "日期", "年月", "月份", "时间", "年份"),
        "department": ("科室名称", "出院科室", "科室", "部门"),
        "outpatient_visits": ("门急诊人次", "门诊人次", "门急诊量", "门诊量"),
        "discharges": ("出院人次", "出院人数", "出院例数"),
        "surgeries": ("住院手术台次", "手术台次", "手术例数"),
        "medical_revenue": ("总收入", "科室总收入", "医疗收入", "业务收入"),
        "medical_expense": ("总支出", "医疗支出", "业务支出", "总成本"),
        "consumables_expense": ("耗材支出", "卫生材料费", "耗材费"),
    },
    "drg": {
        "department": ("出院科室", "科室名称", "科室"),
        "case_no": ("病案号", "住院号", "病例号", "case_no"),
        "insurance_type": ("参保类型", "险种", "医保类型"),
        "admit_date": ("入院日期", "入院时间"),
        "discharge_date": ("出院日期", "出院时间"),
        "settlement_date": ("结算日期", "结算时间"),
        "main_diag_code": ("主诊断ICD10", "主要诊断编码", "主要诊断"),
        "main_diag_name": ("主要诊断名称", "主诊断名称"),
        "surgery_code": ("主手术ICD9", "手术编码"),
        "surgery_name": ("主要手术/操作", "手术名称"),
        "los_days": ("住院天数", "平均住院日"),
        "total_cost": ("住院总费用", "总费用", "医疗总费用"),
        "pooled_fund": ("医保统筹支付", "统筹基金", "统筹支付"),
        "drg_code": ("DRG编码", "DRG组代码", "DRG组编码"),
        "drg_name": ("DRG组名称", "DRG名称"),
        "weight": ("RW权重", "权重", "RW"),
        "drg_standard": ("DRG支付标准", "DRG拨付标准", "支付标准"),
        "drg_payable": ("DRG可拨付", "DRG支付标准", "DRG拨付"),
        "profit_loss": ("单病例DRG盈亏", "个人盈亏", "DRG盈亏", "盈亏"),
    },
    "fee": {
        "department": ("执行科室", "开单科室", "科室"),
        "case_no": ("病案号", "住院号"),
        "financial_subject": ("财务科目", "费用类别", "项目类别"),
        "item_name": ("项目名称", "收费项目", "药品/耗材名称"),
        "unit_price": ("单价",),
        "quantity": ("数量",),
        "amount": ("金额", "费用金额"),
        "order_date": ("开单时间", "计费日期", "发生日期"),
    },
}


def _match_headers_for_type(headers: list[str], t_type: str) -> dict[str, str]:
    m: dict[str, str] = {}
    syn_map = _EXTRA_SYNONYMS.get(t_type, {})
    for field_key, cn_label in TEMPLATE_COLUMNS[t_type]:
        clean_lbl = cn_label.replace("(元)", "")
        candidates = list(syn_map.get(field_key, ())) + [cn_label, field_key, clean_lbl]
        matched = None
        # Pass 1: exact match
        for cand in candidates:
            if not cand:
                continue
            for h in headers:
                if h == cand:
                    matched = h
                    break
            if matched:
                break
        # Pass 2: substring match
        if not matched:
            for cand in candidates:
                if not cand or len(cand) < 2:
                    continue
                for h in headers:
                    if cand in h:
                        matched = h
                        break
                if matched:
                    break
        if matched:
            m[field_key] = matched
    return m


def _deterministic_score_and_mapping(headers: list[str], filename: str) -> tuple[str, float, dict[str, str], str]:
    """Rule-based fallback scorer across ops / drg / fee."""
    scores: dict[str, float] = {}
    mappings: dict[str, dict[str, str]] = {}
    fname_lower = filename.lower()

    for t_type in TEMPLATE_COLUMNS:
        m = _match_headers_for_type(headers, t_type)
        mappings[t_type] = m
        score = float(len(m))
        if t_type == "drg" and "case_no" in m:
            score += 3.0
        if t_type == "fee" and "financial_subject" in m and "amount" in m:
            score += 3.0
        if t_type == "ops" and "record_date" in m and ("medical_revenue" in m or "outpatient_visits" in m):
            score += 2.0
        if t_type == "drg" and ("drg" in fname_lower or "结算" in filename or "病案" in filename or "盈亏" in filename):
            score += 2.0
        elif t_type == "fee" and ("费用" in filename or "清单" in filename or "fee" in fname_lower):
            score += 2.0
        elif t_type == "ops" and ("日报" in filename or "运营" in filename or "经营" in filename or "趋势" in filename or "ops" in fname_lower):
            score += 2.0
        scores[t_type] = score

    best_type = max(scores, key=lambda k: scores[k])
    best_matched = len(mappings[best_type])
    conf = min(0.95, max(0.35, round(best_matched / max(1, min(len(headers), 6)), 2)))
    reason = f"规则匹配命中「{TARGET_META[best_type]['label']}」{best_matched} 个字段"
    return best_type, conf, mappings[best_type], reason


def _deterministic_classify_sheet(sheet_name: str, headers: list[str]) -> tuple[str, float, dict[str, str], str]:
    """Classify one sheet inside a multi-sheet workbook into ops | drg | fee | skip."""
    drg_m = _match_headers_for_type(headers, "drg")
    fee_m = _match_headers_for_type(headers, "fee")
    ops_m = _match_headers_for_type(headers, "ops")

    if "case_no" in drg_m and ("drg_code" in drg_m or "total_cost" in drg_m or "main_diag_code" in drg_m):
        return "drg", 0.92, drg_m, f"工作表「{sheet_name}」包含病案号与DRG/住院费用字段，归入DRG结算明细"
    if "case_no" in fee_m and "financial_subject" in fee_m and "amount" in fee_m:
        return "fee", 0.9, fee_m, f"工作表「{sheet_name}」包含病案号、财务科目与金额，归入病例费用明细"
    if "record_date" in ops_m and ("medical_revenue" in ops_m or "outpatient_visits" in ops_m or "discharges" in ops_m):
        # Skip pure annual summary sheets if date col is only 年份 (avoid 12x distortion on monthly dashboards)
        date_col = ops_m["record_date"]
        if date_col in ("年份", "年度") and ("年度" in sheet_name or "总览" in sheet_name):
            return "skip", 0.85, {}, f"工作表「{sheet_name}」为年度汇总表，已跳过以避免与月度经营数据重复统计"
        return "ops", 0.88, ops_m, f"工作表「{sheet_name}」包含时间维度与核心经营指标，归入经营日报"
    return "skip", 0.8, {}, f"工作表「{sheet_name}」非标准经营/DRG/费用明细表，已跳过"


def _extract_json_object(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


def _call_qwen_router(
    filename: str,
    sheet_names: list[str],
    headers: list[str],
    sample_rows: list[dict[str, str]],
    requested_type: str,
) -> dict[str, Any] | None:
    """Ask Qwen to classify the file target table and map non-standard headers."""
    api_key = settings.QWEN_API_KEY.strip()
    base_url = settings.QWEN_BASE_URL.strip().rstrip("/")
    if not api_key or not base_url:
        return None

    schema_summary = {
        k: {
            "label": TARGET_META[k]["label"],
            "description": TARGET_META[k]["desc"],
            "fields": {fk: lbl for fk, lbl in TEMPLATE_COLUMNS[k]},
        }
        for k in ("ops", "drg", "fee")
    }

    system_prompt = (
        "你是医院经营数据中心的数据分流与字段映射专家。"
        "根据上传表格的文件名、工作表名、表头列名和最多3行样例数据，"
        "判断该文件应归入哪一个目标数据表（仅限 ops / drg / fee），"
        "并给出目标字段 key 到实际表头列名的精确映射。"
        "严格要求：\n"
        "1. 只能输出合法 JSON 对象，不要输出任何额外文字。\n"
        "2. import_type 必须是 'ops'、'drg' 或 'fee' 之一。\n"
        "3. column_mapping 中的每个 value 必须是输入 headers 中原样存在的列名，严禁编造列名。\n"
        "4. column_mapping 中的每个 key 必须是该 import_type 允许的标准字段 key。\n"
        "5. confidence 为 0 到 1 之间的小数；reason 用一句简洁中文说明分流依据。"
    )

    user_payload = {
        "requested_type": requested_type,
        "filename": filename,
        "sheet_names": sheet_names[:10],
        "headers": headers[:80],
        "sample_rows": sample_rows[:3],
        "target_schemas": schema_summary,
        "output_format": {
            "import_type": "ops | drg | fee",
            "confidence": 0.95,
            "reason": "一句中文说明为什么归入该表",
            "column_mapping": {"target_field_key": "actual_excel_header"},
        },
    }

    url = f"{base_url}/chat/completions"
    body = {
        "model": settings.QWEN_MODEL,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    }

    try:
        with httpx.Client(timeout=settings.QWEN_TIMEOUT_SECONDS) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
        content_str = data["choices"][0]["message"]["content"]
        return _extract_json_object(content_str)
    except Exception:
        return None


def _call_qwen_multi_sheet_router(
    filename: str,
    sheet_summaries: list[dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """Ask Qwen once to classify every sheet of a multi-sheet workbook into ops / drg / fee / skip."""
    api_key = settings.QWEN_API_KEY.strip()
    base_url = settings.QWEN_BASE_URL.strip().rstrip("/")
    if not api_key or not base_url:
        return None

    schema_summary = {
        k: {
            "label": TARGET_META[k]["label"],
            "description": TARGET_META[k]["desc"],
            "fields": {fk: lbl for fk, lbl in TEMPLATE_COLUMNS[k]},
        }
        for k in ("ops", "drg", "fee")
    }

    system_prompt = (
        "你是医院经营数据中心的多工作表智能分流专家。"
        "用户上传了一个包含多个工作表（Sheet）的医院 Excel 工作簿。"
        "请逐个判断每个工作表应归入哪个目标表（ops / drg / fee），或不适合入库则标为 skip。"
        "严格规则：\n"
        "1. 只能输出合法 JSON 对象，格式为 {\"sheets\": [...]}，不要输出任何额外文字。\n"
        "2. 每个元素必须包含 sheet_name、import_type（ops/drg/fee/skip）、confidence（0~1）、reason（一句中文）、column_mapping（对象）。\n"
        "3. drg 必须是单病例明细表（必须包含病案号/住院号列），DRG分组汇总表应标为 skip。\n"
        "4. fee 必须是单病例逐项费用清单（含病案号+财务科目/金额），财务总账/药耗汇总表应标为 skip。\n"
        "5. ops 应优先选择按日或按月（含日期/年月列）的经营趋势或经营明细表；若工作簿中已有按月/按日 ops 表，纯年度总览/科室年度汇总表应标为 skip，避免与月度数据重复叠加。\n"
        "6. 概览、数据字典、人力资源、设备、质控、医保结算汇总等不对应三张目标表的工作表必须标为 skip。\n"
        "7. column_mapping 中的 value 必须是该工作表 headers 中原样存在的列名，严禁编造。"
    )

    user_payload = {
        "filename": filename,
        "sheets": sheet_summaries,
        "target_schemas": schema_summary,
    }

    url = f"{base_url}/chat/completions"
    body = {
        "model": settings.QWEN_MODEL,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    }

    try:
        with httpx.Client(timeout=max(settings.QWEN_TIMEOUT_SECONDS, 35.0)) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
        parsed = _extract_json_object(data["choices"][0]["message"]["content"])
        sheets = parsed.get("sheets")
        return sheets if isinstance(sheets, list) else None
    except Exception:
        return None


def _smart_inspect_multi_sheet_workbook(
    content: bytes,
    filename: str,
    sheets: list[tuple[str, Any]],
) -> dict[str, Any]:
    """Route a multi-sheet Excel workbook into per-sheet import plans."""
    sheet_names = [s for s, _ in sheets]
    sheet_map = {s: df for s, df in sheets}

    # Special case: if every sheet looks like a per-case fee sheet (our standard multi-sheet fee template)
    all_fee_like = all(
        "financial_subject" in _match_headers_for_type([str(c).strip() for c in df.columns], "fee")
        and "amount" in _match_headers_for_type([str(c).strip() for c in df.columns], "fee")
        for _, df in sheets
    )
    if all_fee_like:
        base_result = inspect_upload_file(content, filename, "fee")
        meta = TARGET_META["fee"]
        base_result.update({
            "routed_by": "rule_fallback",
            "routing_confidence": 0.95,
            "routing_reason": f"检测到 {len(sheets)} 个病例费用明细工作表，已自动合并归入「病例费用明细」",
            "target_label": meta["label"],
            "target_table": meta["table"],
            "target_route": meta["route"],
            "model": "",
            "sheet_plans": [],
        })
        return base_result

    summaries = []
    for sname, df in sheets[:20]:
        hdrs = [str(c).strip() for c in df.columns.tolist()]
        samples = [
            {str(k).strip(): str(v)[:30] for k, v in row.items()}
            for row in df.head(1).fillna("").to_dict(orient="records")
        ]
        summaries.append({
            "sheet_name": sname,
            "row_count": int(len(df)),
            "headers": hdrs[:30],
            "sample_rows": samples,
        })

    qwen_sheets = _call_qwen_multi_sheet_router(filename, summaries)
    qwen_by_name: dict[str, dict[str, Any]] = {}
    if isinstance(qwen_sheets, list):
        for item in qwen_sheets:
            if isinstance(item, dict) and item.get("sheet_name"):
                qwen_by_name[str(item["sheet_name"]).strip()] = item

    routed_by = "qwen" if qwen_by_name else "rule_fallback"
    sheet_plans: list[dict[str, Any]] = []
    skipped_sheets: list[dict[str, str]] = []

    for sname, df in sheets:
        hdrs = [str(c).strip() for c in df.columns.tolist()]
        hdr_set = set(hdrs)
        r_type, r_conf, r_map, r_reason = _deterministic_classify_sheet(sname, hdrs)

        q_item = qwen_by_name.get(sname)
        if q_item:
            q_type = str(q_item.get("import_type", "skip")).strip().lower()
            if q_type not in ("ops", "drg", "fee", "skip"):
                q_type = "skip"
            try:
                q_conf = max(0.0, min(1.0, float(q_item.get("confidence", 0.85))))
            except (TypeError, ValueError):
                q_conf = 0.85
            q_reason = str(q_item.get("reason", "")).strip() or r_reason

            if q_type == "skip":
                skipped_sheets.append({"sheet_name": sname, "reason": q_reason})
                continue

            allowed_keys = {k for k, _ in TEMPLATE_COLUMNS[q_type]}
            merged_map = _match_headers_for_type(hdrs, q_type)
            raw_map = q_item.get("column_mapping")
            if isinstance(raw_map, dict):
                for k, v in raw_map.items():
                    ks, vs = str(k).strip(), str(v).strip()
                    if ks in allowed_keys and vs in hdr_set:
                        merged_map[ks] = vs

            # Guardrail: drg/fee require case_no; ops requires record_date
            if q_type in ("drg", "fee") and "case_no" not in merged_map:
                skipped_sheets.append({"sheet_name": sname, "reason": f"缺少病案号列，已跳过（{q_reason}）"})
                continue
            if q_type == "ops" and "record_date" not in merged_map:
                skipped_sheets.append({"sheet_name": sname, "reason": f"缺少日期/年月列，已跳过（{q_reason}）"})
                continue

            meta = TARGET_META[q_type]
            sheet_plans.append({
                "sheet_name": sname,
                "import_type": q_type,
                "target_label": meta["label"],
                "target_table": meta["table"],
                "target_route": meta["route"],
                "total_rows": int(len(df)),
                "auto_mapping": merged_map,
                "mapped_count": len(merged_map),
                "routing_confidence": round(q_conf, 2),
                "routing_reason": q_reason,
                "routed_by": "qwen",
            })
        else:
            if r_type == "skip":
                skipped_sheets.append({"sheet_name": sname, "reason": r_reason})
                continue
            meta = TARGET_META[r_type]
            sheet_plans.append({
                "sheet_name": sname,
                "import_type": r_type,
                "target_label": meta["label"],
                "target_table": meta["table"],
                "target_route": meta["route"],
                "total_rows": int(len(df)),
                "auto_mapping": r_map,
                "mapped_count": len(r_map),
                "routing_confidence": round(r_conf, 2),
                "routing_reason": r_reason,
                "routed_by": "rule_fallback",
            })

    if not sheet_plans:
        # Fallback to first sheet as ops so UI still shows a readable inspection result
        base_result = inspect_upload_file(content, filename, "ops")
        meta = TARGET_META["ops"]
        base_result.update({
            "routed_by": routed_by,
            "routing_confidence": 0.3,
            "routing_reason": "未在多工作簿中发现可直接入库的经营/DRG/费用明细工作表",
            "target_label": meta["label"],
            "target_table": meta["table"],
            "target_route": meta["route"],
            "model": settings.QWEN_MODEL if routed_by == "qwen" else "",
            "sheet_plans": [],
            "skipped_sheets": skipped_sheets,
        })
        return base_result

    primary = sheet_plans[0]
    base_result = inspect_upload_file(content, filename, primary["import_type"], sheet_name=primary["sheet_name"])
    total_all_rows = sum(p["total_rows"] for p in sheet_plans)
    summary_parts = [f"「{p['sheet_name']}」→{p['target_label']}({p['total_rows']}行)" for p in sheet_plans]
    base_result.update({
        "sheet_names": sheet_names,
        "total_rows": total_all_rows,
        "auto_mapping": primary["auto_mapping"],
        "routed_by": routed_by,
        "routing_confidence": round(sum(p["routing_confidence"] for p in sheet_plans) / len(sheet_plans), 2),
        "routing_reason": f"从 {len(sheets)} 个工作表中识别出 {len(sheet_plans)} 个可入库工作表：" + "；".join(summary_parts),
        "target_label": primary["target_label"] if len(sheet_plans) == 1 else f"多表自动分流（{len(sheet_plans)}个工作表）",
        "target_table": primary["target_table"],
        "target_route": primary["target_route"],
        "model": settings.QWEN_MODEL if routed_by == "qwen" else "",
        "sheet_plans": sheet_plans,
        "skipped_sheets": skipped_sheets,
    })
    return base_result


def smart_inspect_upload_file(
    content: bytes,
    filename: str,
    requested_type: str = "auto",
) -> dict[str, Any]:
    """Inspect uploaded Excel/CSV and route it via Qwen (with deterministic fallback)."""
    # Multi-sheet workbook auto-routing
    if requested_type == "auto" and not filename.lower().endswith(".csv"):
        all_sheets = _read_all_sheets(content, filename)
        if len(all_sheets) > 1:
            return _smart_inspect_multi_sheet_workbook(content, filename, all_sheets)

    probe_type = requested_type if requested_type in TEMPLATE_COLUMNS else "ops"
    sheet_names, df = _read_uploaded_frames(content, filename, probe_type)
    headers = [str(c).strip() for c in df.columns.tolist()]
    # Truncate cell values so sample payload stays compact
    sample_rows = [
        {str(k).strip(): str(v)[:60] for k, v in row.items()}
        for row in df.head(3).fillna("").to_dict(orient="records")
    ]

    rule_type, rule_conf, rule_map, rule_reason = _deterministic_score_and_mapping(headers, filename)
    qwen_raw = _call_qwen_router(filename, sheet_names, headers, sample_rows, requested_type)

    routed_by = "rule_fallback"
    final_type = requested_type if requested_type in TEMPLATE_COLUMNS else rule_type
    final_conf = rule_conf
    final_reason = rule_reason
    validated_qwen_map: dict[str, str] = {}

    if isinstance(qwen_raw, dict):
        q_type = str(qwen_raw.get("import_type", "")).strip().lower()
        if requested_type == "auto" and q_type in TEMPLATE_COLUMNS:
            final_type = q_type
        elif requested_type in TEMPLATE_COLUMNS:
            final_type = requested_type

        allowed_keys = {k for k, _ in TEMPLATE_COLUMNS[final_type]}
        header_set = set(headers)
        raw_map = qwen_raw.get("column_mapping")
        if isinstance(raw_map, dict):
            for k, v in raw_map.items():
                ks, vs = str(k).strip(), str(v).strip()
                if ks in allowed_keys and vs in header_set:
                    validated_qwen_map[ks] = vs

        if q_type in TEMPLATE_COLUMNS:
            routed_by = "qwen"
            try:
                final_conf = max(0.0, min(1.0, float(qwen_raw.get("confidence", 0.9))))
            except (TypeError, ValueError):
                final_conf = 0.85
            q_reason = str(qwen_raw.get("reason", "")).strip()
            if q_reason:
                final_reason = q_reason

    # Re-run standard inspection with the resolved final_type (handles multi-sheet fee workbooks properly)
    base_result = inspect_upload_file(content, filename, final_type)

    # Merge: Qwen semantic mapping takes priority, deterministic exact matches fill any gaps
    merged_mapping = dict(base_result.get("auto_mapping") or {})
    if routed_by == "rule_fallback" and final_type == rule_type:
        merged_mapping.update(rule_map)
    merged_mapping.update(validated_qwen_map)

    meta = TARGET_META[final_type]
    base_result["auto_mapping"] = merged_mapping
    base_result["routed_by"] = routed_by
    base_result["routing_confidence"] = round(final_conf, 2)
    base_result["routing_reason"] = final_reason
    base_result["target_label"] = meta["label"]
    base_result["target_table"] = meta["table"]
    base_result["target_route"] = meta["route"]
    base_result["model"] = settings.QWEN_MODEL if routed_by == "qwen" else ""
    return base_result


NAV_CATALOG: list[dict[str, Any]] = [
    {"route": "/", "label": "医院经营驾驶舱", "desc": "全院首页总览、核心KPI、月度收入费用结余趋势、近7天春节/流感/农忙波动预警", "keywords": ["首页", "总览", "驾驶舱", "整体", "大盘", "赚", "收入趋势", "最近一周", "近7天"]},
    {"route": "/executive-briefs", "label": "院长经营速报", "desc": "一页纸管理层速报、核心结论、重点风险与会议汇报摘要", "keywords": ["速报", "院长", "汇报", "总结", "一页纸", "开会", "简报"]},
    {"route": "/analysis-workspace", "label": "智能经营分析", "desc": "统一可比口径经营分析工作台、环比同比变化与证据链追溯", "keywords": ["经营分析", "环比", "同比", "口径", "证据链", "指标分析"]},
    {"route": "/anomalies", "label": "异常发现中心", "desc": "自动发现收入骤降、费用异常、量价背离与异常处置流转", "keywords": ["异常", "预警", "报警", "骤降", "异动", "暴跌", "暴涨", "不对劲"]},
    {"route": "/attributions", "label": "多维归因分析", "desc": "拆解为什么收入下降或成本上升、按科室和结构定位盈亏原因", "keywords": ["归因", "为什么", "原因", "亏钱", "亏损原因", "怎么降了", "怎么涨了", "拆解", "拉低", "拉高"]},
    {"route": "/drg-intelligence", "label": "DRG 智能分析", "desc": "DRG深度智能驾驶舱、病组结构、病例复杂度、成本离散度CV与控费机会", "keywords": ["drg智能", "复杂度", "离散度", "cv", "结构分析", "控费机会", "高耗"]},
    {"route": "/clinical-compliance", "label": "医疗过程合规中心", "desc": "医嘱执行一致性、无医嘱执行、停止医嘱继续执行、抗菌药送检合规核查", "keywords": ["合规", "医嘱", "执行", "抗菌", "送检", "诊疗过程", "医疗过程"]},
    {"route": "/external-events", "label": "外部环境关联分析", "desc": "春节返乡出院、冬春季流感高发、农村春耕播种、秋收农忙、天气及Trace外部事件对照分析", "keywords": ["春节", "过年", "流感", "疫情", "农忙", "春耕", "播种", "秋收", "天气", "外部", "trace", "节假日", "出院潮"]},
    {"route": "/improvements", "label": "改进追踪与效果验证", "desc": "整改措施立项、科室执行跟进、整改前后指标是否改善验证", "keywords": ["改进", "整改", "追踪", "闭环", "效果", "复核", "落实"]},
    {"route": "/targets-budget", "label": "经营目标与预算执行", "desc": "设定月度年度经营目标、预算完成率与偏差预警", "keywords": ["目标", "预算", "完成率", "计划", "kpi目标", "任务"]},
    {"route": "/forecasts", "label": "经营预测与情景模拟", "desc": "未来趋势预测、调参测算门诊涨跌或药耗下降对结余的影响", "keywords": ["预测", "模拟", "情景", "未来", "推演", "如果", "测算", "下个月"]},
    {"route": "/knowledge", "label": "医院经营知识库", "desc": "指标口径词典、分析规则库与医院经营管理案例沉淀", "keywords": ["知识库", "词典", "规则", "定义", "公式", "怎么算"]},
    {"route": "/reports", "label": "经营分析报告中心", "desc": "生成、查看和管理周期性医院经营分析正式报告", "keywords": ["报告", "月报", "季报", "年报", "生成报告"]},
    {"route": "/departments", "label": "科室经营分析中心", "desc": "按单个临床科室钻取收入、出院、手术、床位与科室对比", "keywords": ["科室", "内科", "外科", "骨科", "儿科", "妇产", "排名", "各科"]},
    {"route": "/drg", "label": "DRG 明细与六步法", "desc": "单病例DRG结算明细、病案号查询、医师散点、六步法定位亏损病组并导出CSV", "keywords": ["drg明细", "六步法", "病案号", "单病例", "医生", "医师", "亏损病组", "结算明细", "导出drg"]},
    {"route": "/insurance-audit", "label": "医保五合理核查", "desc": "合理检查、合理用药、合理治疗、合理收费、合理住院风险病例核查与导出", "keywords": ["五合理", "医保", "飞检", "乱收费", "乱住院", "分解住院", "过度检查", "过度用药", "高风险", "违规"]},
    {"route": "/drg-migration", "label": "DRG 2.0 / 3.0 对比与迁移", "desc": "上传DRG 2.0/3.0官方PDF/Excel目录、删DRG文件、结构化差异比对与迁移影响模拟", "keywords": ["2.0", "3.0", "迁移", "对比", "版本", "官方文件", "pdf", "删drg", "新旧", "政策差异"]},
    {"route": "/clinical-pathway", "label": "临床路径变异监控", "desc": "按DRG病组监测住院日超标、费用超标路径变异病例与达标率", "keywords": ["路径", "临床路径", "变异", "住院日", "超时", "超费", "达标率", "床日"]},
    {"route": "/data-center", "label": "数据中心", "desc": "查看/删除历史导入批次、一键清空业务数据、质检明细、科室别名与费用映射配置", "keywords": ["数据中心", "批次", "删除数据", "删文件", "清空", "质检", "别名", "映射", "模板"]},
    {"route": "/quick-upload", "label": "数据导入", "desc": "拖入Excel/CSV表格、Qwen自动识别去向并分流入库、撤回刚导入的文件", "keywords": ["导入", "上传", "excel", "表格", "csv", "拖入", "录数据", "放数据", "qwen"]},
    {"route": "/system", "label": "系统管理", "desc": "账号密码管理、RBAC角色权限、医院参数阈值配置与操作审计日志", "keywords": ["系统", "账号", "密码", "用户", "权限", "角色", "阈值", "审计日志", "设置"]},
]


def resolve_smart_navigation(query: str, allowed_routes: set[str] | None = None) -> dict[str, Any]:
    """Infer target page route from a fuzzy Chinese/English user query (Qwen + deterministic fallback)."""
    q = (query or "").strip()
    catalog = [item for item in NAV_CATALOG if allowed_routes is None or item["route"] in allowed_routes]
    if not catalog:
        catalog = NAV_CATALOG
    by_route = {item["route"]: item for item in catalog}

    if not q:
        first = catalog[0]
        return {
            "route": first["route"],
            "label": first["label"],
            "reason": "默认返回医院经营驾驶舱",
            "routed_by": "rule_fallback",
            "confidence": 1.0,
            "alternatives": [],
        }

    q_low = q.lower()
    scored: list[tuple[float, dict[str, Any]]] = []
    for item in catalog:
        score = 0.0
        lbl_low = item["label"].lower()
        if q_low == lbl_low or q_low == item["route"]:
            score += 20.0
        elif q_low in lbl_low or lbl_low in q_low:
            score += 10.0
        for kw in item["keywords"]:
            kw_low = kw.lower()
            if kw_low in q_low:
                score += 4.0 + len(kw_low) * 0.4
            elif q_low in kw_low and len(q_low) >= 2:
                score += 2.5
        if q_low in item["desc"].lower():
            score += 3.0
        # Character bigram overlap for very fuzzy phrasing
        if len(q_low) >= 2:
            hay = (item["label"] + " " + item["desc"] + " " + " ".join(item["keywords"])).lower()
            bigrams = {q_low[i:i + 2] for i in range(len(q_low) - 1)}
            hits = sum(1 for bg in bigrams if bg in hay)
            score += hits * 0.8
        scored.append((score, item))

    scored.sort(key=lambda x: -x[0])
    top_score, top_item = scored[0]
    alts = [{"route": it["route"], "label": it["label"]} for sc, it in scored[1:4] if sc > 0]

    # Exact title/route hit -> instant return without LLM latency
    if top_score >= 18.0:
        return {
            "route": top_item["route"],
            "label": top_item["label"],
            "reason": f"精准命中「{top_item['label']}」",
            "routed_by": "rule_exact",
            "confidence": 0.99,
            "alternatives": alts,
        }

    # Try Qwen semantic intent routing for natural-language / fuzzy queries
    api_key = settings.QWEN_API_KEY.strip()
    base_url = settings.QWEN_BASE_URL.strip().rstrip("/")
    if api_key and base_url:
        sys_prompt = (
            "你是医院经营管理平台(Hospital Insight)的智能导航助手。"
            "根据用户的模糊自然语言输入，从候选页面列表中推测用户最想打开的页面。"
            "只输出合法 JSON：{\"route\": \"/xxx\", \"confidence\": 0.92, \"reason\": \"一句简短中文解释为什么跳这个页面\"}。"
            "route 必须严格来自候选列表，严禁编造。"
        )
        candidates = [{"route": it["route"], "label": it["label"], "desc": it["desc"]} for it in catalog]
        try:
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": settings.QWEN_MODEL,
                        "temperature": 0.1,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": json.dumps({"query": q, "pages": candidates}, ensure_ascii=False)},
                        ],
                    },
                )
                resp.raise_for_status()
                parsed = _extract_json_object(resp.json()["choices"][0]["message"]["content"])
                q_route = str(parsed.get("route", "")).strip()
                if q_route in by_route:
                    chosen = by_route[q_route]
                    reason = str(parsed.get("reason", "")).strip() or f"Qwen 推测你希望查看「{chosen['label']}」"
                    try:
                        conf = max(0.0, min(1.0, float(parsed.get("confidence", 0.9))))
                    except (TypeError, ValueError):
                        conf = 0.88
                    alt_list = [
                        {"route": it["route"], "label": it["label"]}
                        for _, it in scored[:4]
                        if it["route"] != q_route
                    ][:3]
                    return {
                        "route": chosen["route"],
                        "label": chosen["label"],
                        "reason": reason,
                        "routed_by": "qwen",
                        "confidence": round(conf, 2),
                        "alternatives": alt_list,
                    }
        except Exception:
            pass

    return {
        "route": top_item["route"],
        "label": top_item["label"],
        "reason": f"关键词模糊匹配至「{top_item['label']}」" if top_score > 0 else "未找到强匹配，默认打开医院经营驾驶舱",
        "routed_by": "rule_fallback",
        "confidence": round(min(0.92, max(0.45, top_score / 12.0)), 2) if top_score > 0 else 0.4,
        "alternatives": alts,
    }
