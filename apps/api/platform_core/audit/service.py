from __future__ import annotations

import contextvars

from django.utils import timezone

from platform_core.audit.models import AuditEvent

_UNSET = object()

# Request-scoped acting-as attribution (D3.2/D3.4). Set by HasActionPermission
# from the *server-evaluated* AuthorizationDecision -- never from client
# input. ActingContextMiddleware resets this in a finally block so a reused
# thread can never leak attribution across requests.
# Context value: (legacy_delegation_id, acting_for_user_id, delegation_grant_id)
_acting_context: contextvars.ContextVar = contextvars.ContextVar(
    "acting_context", default=(None, None, None)
)


def set_acting_context(delegation_id, acting_for_user_id, delegation_grant_id=None):
    return _acting_context.set((delegation_id, acting_for_user_id, delegation_grant_id))


def reset_acting_context(token) -> None:
    if token is not None:
        _acting_context.reset(token)


def get_acting_context():
    return _acting_context.get()


def _resolve_delegation_grant(tenant, grant_ref, acting_ref):
    """Validate (grant_ref, acting_ref); return (grant, delegator_user_id)."""
    if grant_ref is None:
        if acting_ref is not None:
            raise ValueError("acting_for without a delegation is not a delegation attribution.")
        return None, None
    from platform_core.authorization.models import DelegationGrant

    grant = (
        DelegationGrant.objects.select_related("delegator_membership")
        .filter(id=grant_ref)
        .first()
    )
    if grant is None:
        raise ValueError("Unknown delegation grant for audit attribution.")
    if tenant is not None and grant.tenant_id != tenant.id:
        raise ValueError("Delegation grant belongs to a different tenant.")
    if grant.status != DelegationGrant.Status.ACTIVE:
        raise ValueError("Delegation grant is not active.")
    now = timezone.now()
    if grant.effective_from and grant.effective_from > now:
        raise ValueError("Delegation grant is not yet effective.")
    if grant.expires_at and grant.expires_at <= now:
        raise ValueError("Delegation grant has expired.")
    if grant.acceptance_required and not (
        grant.accepted_at and grant.accepted_by_id == grant.recipient_id
    ):
        raise ValueError("Delegation grant acceptance is not satisfied.")
    if acting_ref is not None and str(acting_ref) != str(grant.delegator_id):
        raise ValueError("acting_for does not match the delegating user.")
    return grant, grant.delegator_id


def _resolve_delegation(tenant, delegation_ref, acting_ref):
    """Validate (delegation_ref, acting_ref); return (delegation, user_id)."""
    if delegation_ref is None and acting_ref is None:
        return None, None
    if delegation_ref is None:
        raise ValueError("acting_for without a delegation is not a delegation attribution.")
    from platform_core.authorization.models import Delegation

    delegation = Delegation.objects.select_related(
        "from_assignment__membership"
    ).filter(id=delegation_ref).first()
    if delegation is None:
        raise ValueError("Unknown delegation for audit attribution.")
    if tenant is not None and delegation.tenant_id != tenant.id:
        raise ValueError("Delegation belongs to a different tenant.")
    if delegation.status != Delegation.Status.ACTIVE:
        raise ValueError("Delegation is not active.")
    now = timezone.now()
    if delegation.effective_from and delegation.effective_from > now:
        raise ValueError("Delegation is not yet effective.")
    if delegation.effective_to and delegation.effective_to <= now:
        raise ValueError("Delegation has expired.")
    delegator_id = delegation.from_assignment.membership.user_id
    if acting_ref is not None and str(acting_ref) != str(delegator_id):
        raise ValueError("acting_for does not match the delegating user.")
    return delegation, delegator_id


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
    acting_for_user_id=_UNSET,
    delegation_id=_UNSET,
    delegation_grant_id=_UNSET,
) -> AuditEvent:
    """Record an append-only audit event.

    Acting-as attribution: explicit kwargs win; otherwise the request
    contextvar (set from the evaluated authorization decision) is used;
    otherwise the action is recorded as direct (both fields NULL). Callers
    that have already established direct-only authority may pass explicit
    ``None`` to force direct attribution.
    """
    if (
        acting_for_user_id is _UNSET
        and delegation_id is _UNSET
        and delegation_grant_id is _UNSET
    ):
        ctx_delegation_id, ctx_acting_for_id, ctx_grant_id = _acting_context.get()
    else:
        ctx_delegation_id = None if delegation_id is _UNSET else delegation_id
        ctx_acting_for_id = None if acting_for_user_id is _UNSET else acting_for_user_id
        ctx_grant_id = None if delegation_grant_id is _UNSET else delegation_grant_id
    if ctx_delegation_id and ctx_grant_id:
        raise ValueError("Exactly one delegation reference may be recorded per event.")
    if ctx_grant_id:
        delegation_grant, acting_for_id = _resolve_delegation_grant(
            tenant, ctx_grant_id, ctx_acting_for_id
        )
        delegation = None
    else:
        delegation, acting_for_id = _resolve_delegation(
            tenant, ctx_delegation_id, ctx_acting_for_id
        )
        delegation_grant = None
    return AuditEvent.objects.create(
        tenant=tenant,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        acting_for_id=acting_for_id,
        delegation=delegation,
        delegation_grant=delegation_grant,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        before=before,
        after=after,
        correlation_id=correlation_id,
        source=source,
    )
