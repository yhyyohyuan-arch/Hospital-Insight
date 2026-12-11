"""Smart natural-language navigation & parameter extractor (Qwen + deterministic fallback)."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import httpx

from app.core.config import settings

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
    {"route": "/drg", "label": "DRG 明细与六步法", "desc": "单病例DRG结算明细、病案号查询、医师散点、六步法定位亏损病组并导出CSV", "keywords": ["drg", "drg明细", "六步法", "病案号", "单病例", "医生", "医师", "亏损病组", "盈亏", "结算明细", "导出drg"]},
    {"route": "/insurance-audit", "label": "医保五合理核查", "desc": "合理检查、合理用药、合理治疗、合理收费、合理住院风险病例核查与导出", "keywords": ["五合理", "医保", "飞检", "乱收费", "乱住院", "分解住院", "过度检查", "过度用药", "高风险", "违规"]},
    {"route": "/drg-migration", "label": "DRG 2.0 / 3.0 对比与迁移", "desc": "上传DRG 2.0/3.0官方PDF/Excel目录、删DRG文件、结构化差异比对与迁移影响模拟", "keywords": ["2.0", "3.0", "迁移", "对比", "版本", "官方文件", "pdf", "删drg", "新旧", "政策差异"]},
    {"route": "/clinical-pathway", "label": "临床路径变异监控", "desc": "按DRG病组监测住院日超标、费用超标路径变异病例与达标率", "keywords": ["路径", "临床路径", "变异", "住院日", "超时", "超费", "达标率", "床日"]},
    {"route": "/data-center", "label": "数据中心", "desc": "查看/删除历史导入批次、一键清空业务数据、备份恢复、质检明细、科室别名与费用映射配置", "keywords": ["数据中心", "批次", "删除数据", "删文件", "清空", "备份", "恢复", "质检", "别名", "映射", "模板"]},
    {"route": "/quick-upload", "label": "数据导入", "desc": "拖入Excel/CSV表格、Qwen自动识别去向并分流入库、撤回刚导入的文件", "keywords": ["导入", "上传", "excel", "表格", "csv", "拖入", "录数据", "放数据", "qwen"]},
    {"route": "/system", "label": "系统管理", "desc": "账号密码管理、RBAC角色权限、五合理阈值/地区节令配置与操作审计日志", "keywords": ["系统", "账号", "密码", "用户", "权限", "角色", "阈值", "审计日志", "设置"]},
]


def _extract_query_params(query: str, department_names: list[str] | None = None) -> dict[str, str]:
    """Deterministically extract optional month (YYYY-MM) and department name from a natural query."""
    params: dict[str, str] = {}
    # Match explicit YYYY-MM or YYYY年MM月
    m_full = re.search(r"(20\d{2})[-/年](\d{1,2})月?", query)
    if m_full:
        yr, mo = int(m_full.group(1)), int(m_full.group(2))
        if 1 <= mo <= 12:
            params["month"] = f"{yr}-{mo:02d}"
    else:
        m_mo = re.search(r"(?<!\d)(\d{1,2})月", query)
        if m_mo:
            mo = int(m_mo.group(1))
            if 1 <= mo <= 12:
                params["month"] = f"{date.today().year}-{mo:02d}"

    # Match known hospital department names (longest match first)
    if department_names:
        for dname in sorted(department_names, key=len, reverse=True):
            if dname and len(dname) >= 2 and dname in query:
                params["dept"] = dname
                break
    return params


def _extract_json(text: str) -> dict[str, Any]:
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


def resolve_smart_navigation(
    query: str,
    allowed_routes: set[str] | None = None,
    department_names: list[str] | None = None,
) -> dict[str, Any]:
    """Infer target page route + filter params from a fuzzy Chinese/English user query."""
    q = (query or "").strip()
    catalog = [item for item in NAV_CATALOG if allowed_routes is None or item["route"] in allowed_routes]
    if not catalog:
        catalog = NAV_CATALOG
    by_route = {item["route"]: item for item in catalog}
    extracted_params = _extract_query_params(q, department_names)

    if not q:
        first = catalog[0]
        return {
            "route": first["route"],
            "label": first["label"],
            "reason": "默认返回医院经营驾驶舱",
            "routed_by": "rule_fallback",
            "confidence": 1.0,
            "params": {},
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
        if len(q_low) >= 2:
            hay = (item["label"] + " " + item["desc"] + " " + " ".join(item["keywords"])).lower()
            bigrams = {q_low[i:i + 2] for i in range(len(q_low) - 1)}
            score += sum(1 for bg in bigrams if bg in hay) * 0.8
        scored.append((score, item))

    scored.sort(key=lambda x: -x[0])
    top_score, top_item = scored[0]
    alts = [{"route": it["route"], "label": it["label"]} for sc, it in scored[1:4] if sc > 0]

    if top_score >= 18.0:
        return {
            "route": top_item["route"],
            "label": top_item["label"],
            "reason": f"精准命中「{top_item['label']}」",
            "routed_by": "rule_exact",
            "confidence": 0.99,
            "params": extracted_params,
            "alternatives": alts,
        }

    api_key = settings.QWEN_API_KEY.strip()
    base_url = settings.QWEN_BASE_URL.strip().rstrip("/")
    if api_key and base_url:
        sys_prompt = (
            "你是医院经营管理平台(Hospital Insight)的智能导航助手。"
            "根据用户的模糊自然语言输入，从候选页面列表中推测用户最想打开的页面。"
            "只输出合法 JSON：{\"route\": \"/xxx\", \"confidence\": 0.92, \"reason\": \"一句简短中文解释\"}。"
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
                parsed = _extract_json(resp.json()["choices"][0]["message"]["content"])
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
                        "params": extracted_params,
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
        "params": extracted_params,
        "alternatives": alts,
    }
