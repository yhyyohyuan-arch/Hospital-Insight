"""Incremental migration script for Hospital Insight 3.0 (13 hi3_* tables).

Supports:
- upgrade(engine): creates all 13 hi3_* tables idempotently without touching existing 37 tables.
- downgrade(engine): drops only the 13 hi3_* tables in reverse FK dependency order.
"""

from __future__ import annotations

from sqlalchemy.engine import Engine

from app.modules.hi3.models import (
    Hi3AlertReview,
    Hi3ClinicalOrder,
    Hi3ComplianceAlert,
    Hi3ComplianceRule,
    Hi3DrgImpactRun,
    Hi3DrgParsedItem,
    Hi3DrgPolicyDocument,
    Hi3DrgPolicyVersion,
    Hi3DrgVersionDiff,
    Hi3OrderExecution,
    Hi3OrderExecutionMatch,
    Hi3RemediationTask,
    Hi3TraceIngestLog,
)

HI3_TABLES_CREATE_ORDER = [
    Hi3ClinicalOrder.__table__,
    Hi3OrderExecution.__table__,
    Hi3OrderExecutionMatch.__table__,
    Hi3ComplianceRule.__table__,
    Hi3ComplianceAlert.__table__,
    Hi3AlertReview.__table__,
    Hi3DrgPolicyVersion.__table__,
    Hi3DrgPolicyDocument.__table__,
    Hi3DrgParsedItem.__table__,
    Hi3DrgVersionDiff.__table__,
    Hi3DrgImpactRun.__table__,
    Hi3RemediationTask.__table__,
    Hi3TraceIngestLog.__table__,
]


def upgrade(bind_engine: Engine) -> list[str]:
    """Create all HI 3.0 tables idempotently."""
    created: list[str] = []
    for table in HI3_TABLES_CREATE_ORDER:
        table.create(bind=bind_engine, checkfirst=True)
        created.append(table.name)
    return created


def downgrade(bind_engine: Engine) -> list[str]:
    """Drop only HI 3.0 tables in reverse FK dependency order."""
    dropped: list[str] = []
    for table in reversed(HI3_TABLES_CREATE_ORDER):
        table.drop(bind=bind_engine, checkfirst=True)
        dropped.append(table.name)
    return dropped
