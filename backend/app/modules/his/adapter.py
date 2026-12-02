from abc import ABC, abstractmethod
from datetime import date
from typing import Any
from pydantic import BaseModel


class HisSyncResult(BaseModel):
    adapter: str
    scope: str
    status: str
    record_count: int = 0
    message: str


class HISAdapter(ABC):
    """Abstract interface for read-only HIS integration (API / Read-only DB / Exported Files)."""

    adapter_name: str = "base"

    @abstractmethod
    def test_connection(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def fetch_daily_summary(self, start_date: date, end_date: date) -> HisSyncResult:
        raise NotImplementedError


class MockHISAdapter(HISAdapter):
    adapter_name = "mock_his_adapter"

    def test_connection(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter_name,
            "connected": False,
            "mode": "reserved_mock",
            "message": "HIS 只读接口已预留（当前运行在模拟数据与 Excel 导入模式，未连接真实 HIS 数据库）",
        }

    def fetch_daily_summary(self, start_date: date, end_date: date) -> HisSyncResult:
        return HisSyncResult(
            adapter=self.adapter_name,
            scope=f"{start_date.isoformat()}~{end_date.isoformat()}",
            status="reserved",
            record_count=0,
            message="HIS 定时同步接口已预留，需经医院信息科授权配置后启用。",
        )
