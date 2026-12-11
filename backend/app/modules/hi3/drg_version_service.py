"""Stage 4, 5 & 6: DRG Version Document Center, Structured Diff Engine, Impact Analysis & Remediation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelExpenseItem,
    DrgIntelGroup,
    DrgIntelSettlement,
)
from app.modules.hi3.models import (
    Hi3ClinicalOrder,
    Hi3DrgImpactRun,
    Hi3DrgParsedItem,
    Hi3DrgPolicyDocument,
    Hi3DrgPolicyVersion,
    Hi3DrgVersionDiff,
    Hi3RemediationTask,
)

SUPPORTED_EXTS = {"pdf", "xlsx", "xls", "docx", "csv"}
ENTITY_CATEGORIES = {
    "grouping_rule",
    "drg_group",
    "diagnosis_code",
    "procedure_code",
    "drug_catalog",
    "treatment_item",
    "exam_lab_item",
    "medical_service",
    "consumable",
    "payment_param",
}

DEFAULT_DOC_STORAGE = Path(__file__).resolve().parents[4] / "data" / "drg_documents"


def _normalize_category(raw: str | None) -> str:
    val = (raw or "").strip().lower()
    if val in ENTITY_CATEGORIES:
        return val
    alias = {
        "分组规则": "grouping_rule",
        "drg组": "drg_group",
        "drg组别": "drg_group",
        "诊断编码": "diagnosis_code",
        "手术编码": "procedure_code",
        "操作编码": "procedure_code",
        "药品目录": "drug_catalog",
        "治疗项目": "treatment_item",
        "检查检验": "exam_lab_item",
        "医疗服务": "medical_service",
        "耗材": "consumable",
        "支付参数": "payment_param",
    }
    return alias.get(val, "drg_group")


def _extract_items_from_rows(rows: list[dict[str, Any]], default_page: str = "1") -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_codes: set[tuple[str, str]] = set()
    code_keys = ("item_code", "编码", "code", "项目编码", "DRG编码", "DRG组代码", "病组编码", "诊断编码", "手术编码")
    name_keys = ("item_name", "名称", "name", "项目名称", "DRG名称", "DRG组名称", "病组名称", "诊断名称", "手术名称")
    for idx, r in enumerate(rows, start=1):
        code = ""
        for k in code_keys:
            v = r.get(k)
            if v is not None and str(v).strip() != "":
                code = str(v).strip()
                break
        name = ""
        for k in name_keys:
            v = r.get(k)
            if v is not None and str(v).strip() != "":
                name = str(v).strip()
                break
        if not code or not name:
            continue
        # Skip category divider rows like "11 | (一)一般医疗服务" or non-code headers
        if code in code_keys or name in name_keys or len(code) < 3:
            continue
        raw_cat = r.get("entity_category") or r.get("类别") or r.get("category")
        if raw_cat:
            cat = _normalize_category(str(raw_cat))
        elif "项目编码" in r or "计价单位" in r or "项目内涵" in r:
            cat = "medical_service"
        else:
            cat = "drg_group"
        key = (cat, code)
        if key in seen_codes:
            continue
        seen_codes.add(key)
        scope = str(r.get("applicable_scope") or r.get("适用范围") or "全院通用").strip()
        attrs_raw = r.get("attributes") or r.get("属性") or {}
        if isinstance(attrs_raw, str):
            try:
                attrs = json.loads(attrs_raw)
            except Exception:
                attrs = {"raw": attrs_raw}
        elif isinstance(attrs_raw, dict):
            attrs = attrs_raw
        else:
            attrs = {}
        # Capture extra columns like weight / benchmark_cost / price / unit
        for k in ("weight", "benchmark_cost", "payment_rate", "权重", "基准费用", "计价单位", "计价\n单位", "除外内容"):
            if r.get(k) not in (None, ""):
                attrs[k.replace("\n", "")] = str(r[k]).strip()[:120]
        items.append(
            {
                "entity_category": cat,
                "item_code": code[:64],
                "item_name": name[:200],
                "applicable_scope": scope[:128],
                "attributes": attrs,
                "source_page": str(r.get("source_page") or r.get("页码") or default_page),
                "source_section": str(r.get("source_section") or r.get("章节") or "正文"),
                "source_table_ref": str(r.get("source_table_ref") or r.get("表格位置") or f"Row {idx}"),
                "evidence_text": str(r.get("evidence_text") or r.get("原文证据") or f"{code} {name}")[:300],
            }
        )
    return items


_RE_DRG_LINE = re.compile(r"^([A-Z]{2}\d[0-9A-Z])\s+([\u4e00-\u9fff].{1,90})$")
_RE_ICD10_LINE = re.compile(r"^([A-Z]\d{2}\.[0-9A-Za-z+*]{1,12})\s+([\u4e00-\u9fff].{1,90})$")
_RE_ICD9_LINE = re.compile(r"^(\d{2}\.\d{2,4}(?:x\d+)?)\s+([\u4e00-\u9fff].{1,90})$")
_RE_SVC_LINE = re.compile(r"^([A-Z]{3,4}\d{4,6})\s+([\u4e00-\u9fff][\u4e00-\u9fff0-9()（）、/·-]{1,50})")


def _is_clean_text(s: str) -> bool:
    """Reject binary mojibake / control characters."""
    if not s:
        return False
    bad = sum(1 for ch in s if ord(ch) < 32 or (0x80 <= ord(ch) <= 0xFF))
    return bad == 0


def _extract_official_pdf_lines(
    page_text: str,
    page_no: int,
    seen: set[tuple[str, str]],
) -> list[dict[str, Any]]:
    """Extract real Chinese DRG groups, ICD-10/ICD-9 codes, and medical service items from PDF page text."""
    out: list[dict[str, Any]] = []
    for line_no, raw in enumerate(page_text.splitlines(), start=1):
        line = re.sub(r"\s+", " ", raw).strip()
        if len(line) < 5 or "……" in line or "...." in line:
            continue
        cat: str | None = None
        code = ""
        name = ""
        m = _RE_DRG_LINE.match(line)
        if m:
            cat, code, name = "drg_group", m.group(1), m.group(2).strip()
        else:
            m = _RE_SVC_LINE.match(line)
            if m:
                cat, code, name = "medical_service", m.group(1), m.group(2).strip()
            else:
                m = _RE_ICD10_LINE.match(line)
                if m:
                    cat, code, name = "diagnosis_code", m.group(1), m.group(2).strip()
                else:
                    m = _RE_ICD9_LINE.match(line)
                    if m:
                        cat, code, name = "procedure_code", m.group(1), m.group(2).strip()
        if not cat or not _is_clean_text(code) or not _is_clean_text(name):
            continue
        key = (cat, code)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "entity_category": cat,
                "item_code": code[:64],
                "item_name": name[:200],
                "applicable_scope": "全院通用",
                "attributes": {},
                "source_page": str(page_no),
                "source_section": "PDF官方目录",
                "source_table_ref": f"P{page_no}-L{line_no}",
                "evidence_text": line[:300],
            }
        )
    return out


def _parse_text_lines(text: str, default_section: str = "正文") -> list[dict[str, Any]]:
    """Parse structured pipe/tab-delimited policy lines from DOCX/PDF text."""
    items: list[dict[str, Any]] = []
    for idx, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[|\t]", line) if p.strip()]
        if len(parts) >= 3:
            cat = _normalize_category(parts[0])
            code, name = parts[1], parts[2]
            scope = parts[3] if len(parts) >= 4 else "全院通用"
            attrs_str = parts[4] if len(parts) >= 5 else "{}"
            try:
                attrs = json.loads(attrs_str)
            except Exception:
                attrs = {"note": attrs_str}
            items.append(
                {
                    "entity_category": cat,
                    "item_code": code,
                    "item_name": name,
                    "applicable_scope": scope,
                    "attributes": attrs,
                    "source_page": "1",
                    "source_section": default_section,
                    "source_table_ref": f"Line {idx}",
                    "evidence_text": line,
                }
            )
    return items


def parse_document_bytes(file_ext: str, content: bytes, parse_all_pages: bool = False) -> list[dict[str, Any]]:
    """Deterministically parse CSV, XLSX, DOCX, PDF, or XLS policy documents."""
    ext = file_ext.lower().lstrip(".")
    if ext not in SUPPORTED_EXTS:
        raise ValueError(f"Unsupported file format: .{ext}")

    if ext == "csv":
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        items = _extract_items_from_rows(list(reader))
        if not items:
            items = _parse_text_lines(text, default_section="CSV正文")
        if not items:
            raise ValueError("CSV 文件未识别到有效结构化条目（需包含 item_code/item_name 或 编码/名称 列）")
        return items

    if ext == "xlsx":
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = list(ws.iter_rows(values_only=True))
        if len(rows_iter) < 2:
            raise ValueError("XLSX 文件为空或缺少数据行")
        # Auto-detect header row in first 10 rows (handles title/banner rows before real headers)
        hdr_idx = 0
        header_hints = ("item_code", "编码", "项目编码", "DRG编码", "名称", "项目名称", "DRG名称")
        for i, row in enumerate(rows_iter[:10]):
            cells = [str(c or "").strip() for c in row]
            if any(any(h in cell for h in header_hints) for cell in cells):
                hdr_idx = i
                break
        headers = [str(h or "").strip() for h in rows_iter[hdr_idx]]
        dict_rows = [dict(zip(headers, r)) for r in rows_iter[hdr_idx + 1:] if any(v is not None for v in r)]
        items = _extract_items_from_rows(dict_rows)
        if not items:
            raise ValueError("XLSX 文件未识别到有效结构化条目（需包含 编码/项目编码 与 名称/项目名称 列）")
        return items

    if ext == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                xml_bytes = zf.read("word/document.xml")
        except Exception as exc:
            raise ValueError(f"DOCX 文件损坏或无法解压: {exc}") from exc
        root = ElementTree.fromstring(xml_bytes)
        texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
        joined = "\n".join(texts)
        items = _parse_text_lines(joined, default_section="DOCX文档")
        if not items:
            raise ValueError("DOCX 文件未提取到结构化政策条目（格式示例：drg_group|EB19|肺部感染|全院通用|{\"weight\":1.2}）")
        return items

    if ext == "pdf":
        if not content.startswith(b"%PDF"):
            raise ValueError("无效的 PDF 文件头（非标准 %PDF 文件）")
        items: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        # 1. Real PDF text extraction via pypdf (decompresses FlateDecode/CMap properly, zero mojibake)
        pypdf_ok = False
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(content))
            pypdf_ok = True
            max_pages = len(reader.pages) if parse_all_pages else min(len(reader.pages), 250)
            max_items = 50000 if parse_all_pages else 3000
            for p_idx in range(max_pages):
                page_text = reader.pages[p_idx].extract_text() or ""
                if not page_text.strip():
                    continue
                pipe_items = [
                    it for it in _parse_text_lines(page_text, default_section=f"PDF第{p_idx + 1}页")
                    if _is_clean_text(it["item_code"]) and _is_clean_text(it["item_name"])
                ]
                for it in pipe_items:
                    key = (it["entity_category"], it["item_code"])
                    if key not in seen:
                        seen.add(key)
                        it["source_page"] = str(p_idx + 1)
                        items.append(it)
                items.extend(_extract_official_pdf_lines(page_text, p_idx + 1, seen))
                if len(items) >= max_items:
                    break
        except Exception:
            pypdf_ok = False

        # 2. Fallback only for synthetic plain-text test PDFs (strictly rejecting binary mojibake)
        if not items and not pypdf_ok:
            decoded = content.decode("utf-8", errors="ignore")
            chunks = re.findall(r"\(([^()]{4,500})\)", decoded)
            clean_chunks = [c for c in chunks if "|" in c and _is_clean_text(c)]
            if clean_chunks:
                items = _parse_text_lines("\n".join(clean_chunks), default_section="PDF正文")

        if not items:
            raise ValueError("PDF 文件未提取到可解析的结构化条目（扫描件或加密 PDF 请先 OCR 后重试）")
        return items

    # xls fallback (tab-delimited or text)
    try:
        text = content.decode("utf-8-sig")
    except Exception as exc:
        raise ValueError("二进制 XLS 文件暂无法直接解析，请另存为 XLSX 或 CSV 后重试") from exc
    items = _parse_text_lines(text, default_section="XLS表格")
    if not items:
        raise ValueError("XLS 文件未识别到有效结构化条目")
    return items


def upload_and_parse_document(
    db: Session,
    *,
    version_id: int,
    filename: str,
    content: bytes,
    uploaded_by: str = "system",
    is_supplement: bool = False,
    storage_dir: Path | None = None,
) -> dict[str, Any]:
    """Save original policy file untouched, detect duplicates via SHA-256, and parse structured items."""
    version = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.id == version_id).first()
    if not version:
        raise ValueError(f"Policy version {version_id} not found")

    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in SUPPORTED_EXTS:
        raise ValueError(f"Unsupported file format '.{ext}'. Allowed: {sorted(SUPPORTED_EXTS)}")

    file_hash = hashlib.sha256(content).hexdigest()
    existing_dup = (
        db.query(Hi3DrgPolicyDocument)
        .filter(Hi3DrgPolicyDocument.version_id == version_id, Hi3DrgPolicyDocument.file_hash == file_hash)
        .first()
    )
    if existing_dup:
        return {
            "duplicate_detected": True,
            "document_id": existing_dup.id,
            "filename": existing_dup.filename,
            "file_hash": file_hash,
            "parse_status": existing_dup.parse_status,
            "message": "检测到重复文件（SHA-256 一致），已复用已有原始文件记录",
        }

    base_dir = (storage_dir or DEFAULT_DOC_STORAGE) / version.version_code
    base_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{file_hash[:12]}_{Path(filename).name}"
    stored_path = base_dir / safe_name
    stored_path.write_bytes(content)  # Original file preserved untouched

    doc = Hi3DrgPolicyDocument(
        version_id=version_id,
        filename=Path(filename).name,
        file_ext=ext,
        file_hash=file_hash,
        file_size_bytes=len(content),
        stored_path=str(stored_path),
        is_supplement=is_supplement,
        parse_status="pending",
        uploaded_by=uploaded_by,
    )
    db.add(doc)
    db.flush()

    _run_parse_for_doc(db, doc, content)
    db.commit()
    db.refresh(doc)
    return {
        "duplicate_detected": False,
        "document_id": doc.id,
        "filename": doc.filename,
        "file_hash": doc.file_hash,
        "stored_path": doc.stored_path,
        "parse_status": doc.parse_status,
        "parse_error": doc.parse_error,
        "parsed_item_count": doc.parsed_item_count,
    }


def _run_parse_for_doc(db: Session, doc: Hi3DrgPolicyDocument, content: bytes) -> None:
    try:
        parsed = parse_document_bytes(doc.file_ext, content)
        db.query(Hi3DrgParsedItem).filter(Hi3DrgParsedItem.document_id == doc.id).delete()
        for item in parsed:
            db.add(
                Hi3DrgParsedItem(
                    version_id=doc.version_id,
                    document_id=doc.id,
                    entity_category=item["entity_category"],
                    item_code=item["item_code"],
                    item_name=item["item_name"],
                    applicable_scope=item["applicable_scope"],
                    attributes_json=json.dumps(item["attributes"], ensure_ascii=False),
                    source_page=item.get("source_page"),
                    source_section=item.get("source_section"),
                    source_table_ref=item.get("source_table_ref"),
                    evidence_text=item.get("evidence_text", ""),
                )
            )
        doc.parse_status = "parsed"
        doc.parse_error = None
        doc.parsed_item_count = len(parsed)
    except Exception as exc:
        doc.parse_status = "failed"
        doc.parse_error = str(exc)
        doc.parsed_item_count = 0


def retry_parse_document(db: Session, document_id: int) -> Hi3DrgPolicyDocument:
    """Retry parsing from the preserved original file on disk."""
    doc = db.query(Hi3DrgPolicyDocument).filter(Hi3DrgPolicyDocument.id == document_id).first()
    if not doc:
        raise ValueError(f"Document {document_id} not found")
    path = Path(doc.stored_path)
    if not path.exists():
        raise ValueError(f"Original file missing at {doc.stored_path}")
    doc.retry_count += 1
    _run_parse_for_doc(db, doc, path.read_bytes())
    db.commit()
    db.refresh(doc)
    return doc


# =====================================================================
# Stage 5: Structured DRG 2.0 / 3.0 Diff Engine
# =====================================================================

def compute_version_diff(db: Session, source_version_id: int, target_version_id: int) -> dict[str, Any]:
    """Compute structured code/attribute/scope diffs between two policy versions."""
    src_ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.id == source_version_id).first()
    tgt_ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.id == target_version_id).first()
    if not src_ver or not tgt_ver:
        raise ValueError("Source or target DRG policy version not found")

    src_items = db.query(Hi3DrgParsedItem).filter(Hi3DrgParsedItem.version_id == source_version_id).all()
    tgt_items = db.query(Hi3DrgParsedItem).filter(Hi3DrgParsedItem.version_id == target_version_id).all()
    docs_map = {d.id: d.filename for d in db.query(Hi3DrgPolicyDocument).all()}

    src_map = {(i.entity_category, i.item_code): i for i in src_items}
    tgt_map = {(i.entity_category, i.item_code): i for i in tgt_items}
    all_keys = sorted(set(src_map.keys()) | set(tgt_map.keys()))

    db.query(Hi3DrgVersionDiff).filter(
        Hi3DrgVersionDiff.source_version_id == source_version_id,
        Hi3DrgVersionDiff.target_version_id == target_version_id,
    ).delete()

    unapproved = (src_ver.review_status != "approved") or (tgt_ver.review_status != "approved")
    counts: dict[str, int] = defaultdict(int)

    def _ev(item: Hi3DrgParsedItem | None) -> dict[str, Any]:
        if not item:
            return {}
        return {
            "document_name": docs_map.get(item.document_id, "政策导入记录"),
            "page": item.source_page,
            "section": item.source_section,
            "table_ref": item.source_table_ref,
            "evidence_text": item.evidence_text,
        }

    for cat, code in all_keys:
        s = src_map.get((cat, code))
        t = tgt_map.get((cat, code))
        if s and not t:
            diff_type = "pending_confirmation" if unapproved else "removed"
            summary = f"目标版本中移除了 {code}（{s.item_name}）"
            name = s.item_name
            before_j, after_j = s.attributes_json, "{}"
        elif t and not s:
            diff_type = "pending_confirmation" if unapproved else "added"
            summary = f"目标版本中新增了 {code}（{t.item_name}）"
            name = t.item_name
            before_j, after_j = "{}", t.attributes_json
        else:
            assert s is not None and t is not None
            s_attrs = json.loads(s.attributes_json or "{}")
            t_attrs = json.loads(t.attributes_json or "{}")
            if s.item_name == t.item_name and s.applicable_scope == t.applicable_scope and s_attrs == t_attrs:
                continue
            if unapproved:
                diff_type = "pending_confirmation"
                summary = f"{code} 存在变更（版本尚未全部审核通过，标记为待确认）"
            elif s.applicable_scope != t.applicable_scope and s_attrs == t_attrs:
                diff_type = "scope_changed"
                summary = f"适用范围由「{s.applicable_scope}」变更为「{t.applicable_scope}」"
            elif s_attrs != t_attrs and s.item_name == t.item_name:
                diff_type = "attribute_changed"
                changed_keys = [k for k in set(s_attrs) | set(t_attrs) if s_attrs.get(k) != t_attrs.get(k)]
                summary = f"结构化属性变更：{', '.join(sorted(changed_keys))}"
            else:
                diff_type = "modified"
                summary = f"条目名称/范围/属性发生综合调整（{s.item_name} -> {t.item_name}）"
            name = t.item_name
            before_j = json.dumps({"name": s.item_name, "scope": s.applicable_scope, "attributes": s_attrs}, ensure_ascii=False)
            after_j = json.dumps({"name": t.item_name, "scope": t.applicable_scope, "attributes": t_attrs}, ensure_ascii=False)

        db.add(
            Hi3DrgVersionDiff(
                source_version_id=source_version_id,
                target_version_id=target_version_id,
                entity_category=cat,
                item_code=code,
                item_name=name,
                diff_type=diff_type,
                before_json=before_j,
                after_json=after_j,
                change_summary=summary,
                source_evidence_json=json.dumps(_ev(s), ensure_ascii=False),
                target_evidence_json=json.dumps(_ev(t), ensure_ascii=False),
            )
        )
        counts[diff_type] += 1

    db.commit()
    return {
        "source_version": src_ver.version_code,
        "target_version": tgt_ver.version_code,
        "total_diffs": sum(counts.values()),
        "breakdown": dict(counts),
        "versions_approved": not unapproved,
    }


# =====================================================================
# Stage 6: Hospital Impact Analysis & Unified Remediation
# =====================================================================

def run_hospital_impact_analysis(db: Session, source_version_id: int, target_version_id: int) -> Hi3DrgImpactRun:
    """Map DRG version diffs to hospital synthetic data; gate regrouping on complete approved rules."""
    src_ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.id == source_version_id).first()
    tgt_ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.id == target_version_id).first()
    if not src_ver or not tgt_ver:
        raise ValueError("Source or target version not found")

    diffs = (
        db.query(Hi3DrgVersionDiff)
        .filter(
            Hi3DrgVersionDiff.source_version_id == source_version_id,
            Hi3DrgVersionDiff.target_version_id == target_version_id,
        )
        .all()
    )
    if not diffs:
        compute_version_diff(db, source_version_id, target_version_id)
        diffs = (
            db.query(Hi3DrgVersionDiff)
            .filter(
                Hi3DrgVersionDiff.source_version_id == source_version_id,
                Hi3DrgVersionDiff.target_version_id == target_version_id,
            )
            .all()
        )

    dept_map = {d.id: d.name for d in db.query(Department).all()}
    cases = db.query(DrgIntelCase).all()
    groupings = {g.case_id: g for g in db.query(DrgIntelCaseGrouping).all()}
    groups = {g.id: g for g in db.query(DrgIntelGroup).all()}
    profiles = {p.case_id: p for p in db.query(DrgIntelClinicalProfile).all()}
    orders = db.query(Hi3ClinicalOrder).all()

    blockers: list[str] = []
    if tgt_ver.review_status != "approved":
        blockers.append(f"目标版本 {tgt_ver.version_code} 尚未人工审核通过（当前状态：{tgt_ver.review_status}）")
    if not tgt_ver.is_rules_complete:
        blockers.append(f"目标版本 {tgt_ver.version_code} 缺少完整官方分组规则，禁止执行历史病例重分组模拟")
    if not cases or any(c.id not in profiles or not profiles[c.id].main_diag_code for c in cases[:10]):
        blockers.append("历史病例缺少必要诊断编码字段")

    regrouping_allowed = len(blockers) == 0

    diff_drg_codes = {d.item_code for d in diffs if d.entity_category == "drg_group"}
    diff_diag_codes = {d.item_code for d in diffs if d.entity_category == "diagnosis_code"}
    diff_drug_codes = {d.item_code for d in diffs if d.entity_category == "drug_catalog"}
    diff_proc_codes = {d.item_code for d in diffs if d.entity_category in ("procedure_code", "treatment_item", "exam_lab_item")}

    # Extract weight changes for simulation
    weight_delta_map: dict[str, float] = {}
    for d in diffs:
        if d.entity_category == "drg_group" and d.diff_type in ("attribute_changed", "modified"):
            try:
                b = json.loads(d.before_json or "{}").get("attributes", {})
                a = json.loads(d.after_json or "{}").get("attributes", {})
                if "weight" in b and "weight" in a:
                    weight_delta_map[d.item_code] = float(a["weight"]) - float(b["weight"])
            except Exception:
                pass

    affected_depts: set[str] = set()
    affected_drgs: set[str] = set()
    affected_case_codes: list[str] = []
    simulated_revenue_delta = 0.0

    for c in cases:
        g = groupings.get(c.id)
        grp = groups.get(g.drg_group_id) if (g and g.drg_group_id) else None
        p = profiles.get(c.id)
        drg_code = grp.drg_code if grp else ""
        if drg_code in diff_drg_codes or (p and p.main_diag_code in diff_diag_codes):
            affected_depts.add(dept_map.get(c.department_id, f"科室{c.department_id}"))
            if drg_code:
                affected_drgs.add(drg_code)
            affected_case_codes.append(c.case_no)
            if regrouping_allowed and drg_code in weight_delta_map:
                # Deterministic simulation: base rate 8500 * weight delta
                simulated_revenue_delta += round(weight_delta_map[drg_code] * 8500.0, 2)

    affected_drugs = sorted({o.item_name for o in orders if o.item_code in diff_drug_codes})
    affected_procedures = sorted({o.item_name for o in orders if o.item_code in diff_proc_codes})

    summary = {
        "result_type": "simulation",
        "result_notice": "模拟测算结果（非真实医保结算结果）",
        "affected_department_count": len(affected_depts),
        "affected_drg_group_count": len(affected_drgs),
        "affected_case_count": len(affected_case_codes),
        "affected_drug_count": len(affected_drugs),
        "affected_procedure_exam_count": len(affected_procedures),
        "simulated_revenue_delta": round(simulated_revenue_delta, 2) if regrouping_allowed else None,
        "regrouping_allowed": regrouping_allowed,
    }
    details = {
        "affected_departments": sorted(affected_depts),
        "affected_drg_groups": sorted(affected_drgs),
        "affected_cases_sample": affected_case_codes[:30],
        "affected_drugs": affected_drugs,
        "affected_procedures_and_exams": affected_procedures,
        "coding_adjustment_needs": [
            f"核对主诊断/手术编码变更条目（共 {len(diff_diag_codes) + len(diff_proc_codes)} 项）",
            "更新病案首页质控校验字典，确保入组依据与官方版本一致",
        ],
        "clinical_management_preparations": [
            "对受影响科室开展新版 DRG 权重与支付参数宣贯",
            "对药品与高值耗材目录变化建立医嘱前置提示",
        ],
    }

    run = Hi3DrgImpactRun(
        run_code=f"IMP-{src_ver.version_code}-TO-{tgt_ver.version_code}-{int(datetime.now(timezone.utc).timestamp())}",
        source_version_id=source_version_id,
        target_version_id=target_version_id,
        result_type="simulation",
        regrouping_allowed=regrouping_allowed,
        blocker_reasons_json=json.dumps(blockers, ensure_ascii=False),
        summary_json=json.dumps(summary, ensure_ascii=False),
        details_json=json.dumps(details, ensure_ascii=False),
        demo_only=True,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run
