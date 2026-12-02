from abc import ABC, abstractmethod
from typing import Any, Literal
from pydantic import BaseModel


class ReportRequest(BaseModel):
    report_type: Literal["html", "xlsx", "pptx", "zip"]
    scope: Literal["hospital", "department", "drg_group", "single_case"]
    period_label: str
    department_id: int | None = None
    drg_code: str | None = None
    case_no: str | None = None


class ReportCapability(BaseModel):
    format: str
    status: str
    description: str


class ReportGenerator(ABC):
    """Reserved interface for HTML / Excel / PPT / ZIP report generation center."""

    @abstractmethod
    def list_capabilities(self) -> list[ReportCapability]:
        raise NotImplementedError

    @abstractmethod
    def generate(self, request: ReportRequest) -> dict[str, Any]:
        raise NotImplementedError


class ReservedReportGenerator(ReportGenerator):
    def list_capabilities(self) -> list[ReportCapability]:
        return [
            ReportCapability(format="HTML", status="reserved", description="交互式经营与 DRG 深度分析报告（含可跳转目录、ECharts 图表与病案号追溯）"),
            ReportCapability(format="Excel (.xlsx)", status="reserved", description="多 Sheet 原始明细、费用对比与 openpyxl 原生图表报告"),
            ReportCapability(format="PPT (.pptx)", status="reserved", description="面向院领导与科室的客观汇报幻灯片"),
            ReportCapability(format="ZIP 批量打包", status="reserved", description="按分析周期批量打包全院及各科室报告"),
        ]

    def generate(self, request: ReportRequest) -> dict[str, Any]:
        return {
            "status": "reserved",
            "request": request.model_dump(),
            "message": "报告中心导出引擎已预留标准接口，当前版本专注核心数据与客观分析能力，后续阶段接入生成。",
        }


class DingTalkNotifier(ABC):
    """Reserved interface for DingTalk webhook (signed Markdown) & enterprise app messages."""

    @abstractmethod
    def status(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def send_markdown(self, title: str, markdown_body: str, mode: str = "webhook") -> dict[str, Any]:
        raise NotImplementedError


class ReservedDingTalkNotifier(DingTalkNotifier):
    def status(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "supported_modes": ["webhook_signed_markdown", "enterprise_work_notice"],
            "message": "钉钉自动汇报接口已预留（日报/周报/月报/异常提醒），当前阶段不发起外网请求。",
        }

    def send_markdown(self, title: str, markdown_body: str, mode: str = "webhook") -> dict[str, Any]:
        return {
            "sent": False,
            "mode": mode,
            "title": title,
            "message": "钉钉推送当前处于预留未启用状态。",
        }
