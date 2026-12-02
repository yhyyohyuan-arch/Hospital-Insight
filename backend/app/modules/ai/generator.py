from typing import Any

RESERVED_NOTICE = "【预留：待接入 AI 与 TraceLens 质量验证后启用】"


class AnalysisReportGenerator:
    """
    Reserved generator for AI narrative explanation & recommendations.
    Strict product rule: NO automated management or clinical recommendations are
    generated until TraceLens quality verification is integrated and enabled.
    """

    def generate_section_placeholder(self, topic: str, evidence_refs: list[str] | None = None) -> dict[str, Any]:
        return {
            "topic": topic,
            "status": "reserved_awaiting_tracelens",
            "notice": RESERVED_NOTICE,
            "evidence_refs": evidence_refs or [],
            "recommendations_enabled": False,
        }
