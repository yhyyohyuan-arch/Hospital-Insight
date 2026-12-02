from abc import ABC, abstractmethod
from typing import Any
from pydantic import BaseModel, Field


class TracePayload(BaseModel):
    trace_id: str
    source_system: str = "Hospital-Insight"
    prompt_version: str
    model_version: str
    input_facts_summary: dict[str, Any] = Field(default_factory=dict)
    output_text: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class EvaluationResult(BaseModel):
    trace_id: str
    evaluator: str = "TraceLens"
    status: str = "reserved"
    score: float | None = None
    passed: bool | None = None
    failure_reasons: list[str] = Field(default_factory=list)
    message: str = "TraceLens 独立验证平台尚未接入，当前仅保留标准数据结构与客户端契约。"


class TraceLensClient(ABC):
    """Decoupled integration contract for the independent TraceLens AI evaluation platform."""

    @abstractmethod
    def status(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def submit_trace(self, payload: TracePayload) -> EvaluationResult:
        raise NotImplementedError


class ReservedTraceLensClient(TraceLensClient):
    def status(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "connected": False,
            "contract_version": "v1.0-draft",
            "message": "TraceLens 质量验证客户端已预留（独立部署、零耦合），待 TraceLens 完成后通过标准 HTTP API 接入。",
        }

    def submit_trace(self, payload: TracePayload) -> EvaluationResult:
        return EvaluationResult(trace_id=payload.trace_id)
