from abc import ABC, abstractmethod
from typing import Any
from pydantic import BaseModel


class LLMRequest(BaseModel):
    model: str = "unconfigured"
    prompt_version: str = "v0"
    system_prompt: str = ""
    user_prompt: str = ""
    structured_facts: dict[str, Any] = {}


class LLMResponse(BaseModel):
    status: str = "reserved"
    content: str
    trace_id: str | None = None


class AIProvider(ABC):
    """OpenAI-compatible abstract interface for future local/private LLM integration."""

    provider_name: str = "reserved_openai_compatible"

    @abstractmethod
    def status(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse:
        raise NotImplementedError


class ReservedAIProvider(AIProvider):
    def status(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "provider": self.provider_name,
            "message": "AI 模型接口已预留（兼容 OpenAI / 本地私有化 Ollama / vLLM），当前阶段严禁调用外部大模型，所有数字由确定性代码计算。",
        }

    def complete(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(
            status="reserved",
            content="【预留：待接入 AI 与 TraceLens 质量验证后启用】",
            trace_id=None,
        )
