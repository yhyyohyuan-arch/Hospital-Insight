from typing import Any


def get_clinical_pathway_reserved_spec() -> dict[str, Any]:
    return {
        "module": "clinical_pathway",
        "status": "reserved",
        "planned_endpoints": [
            "GET /api/v1/clinical-pathways",
            "POST /api/v1/clinical-pathways",
            "GET /api/v1/clinical-pathways/{drg_code}/variance",
        ],
        "planned_capabilities": [
            "临床路径库维护（适用诊断、入院评估、必做/可选检查、治疗与出院条件）",
            "实际病例与临床路径节点的客观偏差比对（检查缺失、住院日偏离、费用偏离）",
            "临床合理变异记录（严禁机械限费损害医疗安全）",
        ],
        "notice": "【预留接口】临床路径管理模块已在架构与路由中预留，待医院正式临床路径标准确定后启用。",
    }
