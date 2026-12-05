"""External Events Stage A foundation contracts."""

from app.modules.external_events.schemas import (
    CorrectionStatus,
    ExternalEvent,
    ExternalEventStatus,
    ExternalEventType,
    apply_event_update,
    build_event_dedup_key,
)

__all__ = [
    "CorrectionStatus",
    "ExternalEvent",
    "ExternalEventStatus",
    "ExternalEventType",
    "apply_event_update",
    "build_event_dedup_key",
]
