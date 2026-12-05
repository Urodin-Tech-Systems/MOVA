from __future__ import annotations

from platform_core.events.models import OutboxEvent


def enqueue_event(
    *,
    tenant,
    event_type: str,
    aggregate_type: str,
    aggregate_id,
    payload: dict | None = None,
    correlation_id: str = "",
) -> OutboxEvent:
    return OutboxEvent.objects.create(
        tenant=tenant,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=str(aggregate_id),
        payload=payload or {},
        correlation_id=correlation_id,
    )
