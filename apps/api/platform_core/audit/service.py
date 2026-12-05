from __future__ import annotations

from platform_core.audit.models import AuditEvent


def record_audit_event(
    *,
    tenant,
    actor=None,
    action: str,
    target_type: str = "",
    target_id: str = "",
    before=None,
    after=None,
    correlation_id: str = "",
    source: str = "api",
) -> AuditEvent:
    return AuditEvent.objects.create(
        tenant=tenant,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        before=before,
        after=after,
        correlation_id=correlation_id,
        source=source,
    )
