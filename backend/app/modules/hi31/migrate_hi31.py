"""Incremental migration script for Hospital Insight 3.1 Stage 1 (hi31_metric_snapshots).

Supports:
- upgrade(engine): creates hi31_metric_snapshots idempotently and adds incremental Stage 1 columns
  (e.g. incomplete_reason) if upgrading an existing Stage 1 table, without touching existing 49 tables.
- downgrade(engine): drops ONLY hi31_metric_snapshots.
"""

from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.modules.hi31.models import (
    Hi31AnomalyEvent,
    Hi31AttributionRun,
    Hi31ExternalCorrelation,
    Hi31ExternalEvent,
    Hi31MetricSnapshot,
)

HI31_STAGE1_TABLES = [
    Hi31MetricSnapshot.__table__,
]

HI31_STAGE2_TABLES = [
    Hi31AnomalyEvent.__table__,
]

HI31_STAGE3_TABLES = [
    Hi31AttributionRun.__table__,
]

HI31_STAGE4_TABLES = [
    Hi31ExternalEvent.__table__,
    Hi31ExternalCorrelation.__table__,
]

HI31_ALL_TABLES = HI31_STAGE1_TABLES + HI31_STAGE2_TABLES + HI31_STAGE3_TABLES + HI31_STAGE4_TABLES


def upgrade(bind_engine: Engine) -> list[str]:
    """Create HI 3.1 tables (Stage 1 + Stage 2) and incremental columns idempotently."""
    created: list[str] = []
    for table in HI31_ALL_TABLES:
        table.create(bind=bind_engine, checkfirst=True)
        created.append(table.name)

    # Incremental column migration for existing hi31_metric_snapshots tables
    insp = inspect(bind_engine)
    existing_cols = {c["name"] for c in insp.get_columns("hi31_metric_snapshots")}
    if "incomplete_reason" not in existing_cols:
        with bind_engine.begin() as conn:
            conn.execute(text("ALTER TABLE hi31_metric_snapshots ADD COLUMN incomplete_reason TEXT"))
    return created


def downgrade(bind_engine: Engine) -> list[str]:
    """Drop ONLY HI 3.1 tables in reverse order."""
    dropped: list[str] = []
    for table in reversed(HI31_ALL_TABLES):
        table.drop(bind=bind_engine, checkfirst=True)
        dropped.append(table.name)
    return dropped


def downgrade_stage2(bind_engine: Engine) -> list[str]:
    """Drop ONLY HI 3.1 Stage 2 tables (preserving Stage 1 hi31_metric_snapshots)."""
    dropped: list[str] = []
    for table in reversed(HI31_STAGE2_TABLES):
        table.drop(bind=bind_engine, checkfirst=True)
        dropped.append(table.name)
    return dropped


def downgrade_stage3_4(bind_engine: Engine) -> list[str]:
    """Drop ONLY HI 3.1 Stage 3 & Stage 4 tables (preserving Stage 1-2)."""
    dropped: list[str] = []
    for table in reversed(HI31_STAGE3_TABLES + HI31_STAGE4_TABLES):
        table.drop(bind=bind_engine, checkfirst=True)
        dropped.append(table.name)
    return dropped
