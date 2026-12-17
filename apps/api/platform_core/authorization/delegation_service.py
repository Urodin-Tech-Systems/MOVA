"""DelegationGrant lifecycle service (D3.5/D3.6b S2, ADR-030).

Single shared service layer for every DelegationGrant transition:
create, recipient acceptance, Tier-2 governance approval application,
suspension, reactivation, recipient withdrawal, revocation and explicit
expiry/activation. Reads/refreshes are side-effect free. Every transition
locks the grant row, re-checks the expected version and legal state, then bumps
``version`` and writes audit +
outbox atomically. Clients never set lifecycle fields directly.

Activation rule (ADR-030 adopted decisions 5-7): a grant becomes
``active`` only when *every* required condition holds at that moment --
recipient acceptance (mandatory for all grants), Tier-2 governance
approval (mandatory when the explicit subset contains any sensitive
permission), the effective window, valid memberships, and the delegator
still holding every delegated permission through the source assignment.
Acceptance never substitutes for governance approval and vice versa.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from platform_core.audit.service import record_audit_event
from platform_core.authorization.bootstrap import ensure_scope
from platform_core.authorization.governance import (
    _grantable_for,
    propose_change,
    sensitive_codes,
)
from platform_core.authorization.models import (
    AccessScope,
    DelegationGrant,
    DelegationGrantPermission,
    GovernanceChange,
    Permission,
    RoleAssignment,
)
from platform_core.authorization.registry import PERMISSIONS
from platform_core.authorization.services import (
    _active_on,
    evaluate_authorization,
    organization_membership_for,
)
from platform_core.events.service import enqueue_event
from platform_core.identity.models import OrganizationMembership, TenantMembership
from platform_core.organizations.models import Organization, OrganizationalUnit
from platform_core.tenants.context import tenant_context

TARGET_TYPE = "delegation_grant"


class DelegationLifecycleError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details


def _err(code, message, status=400, details=None):
    return DelegationLifecycleError(code, message, status, details)


# --- serialisation / derived lifecycle state -------------------------------


def _permission_codes(grant) -> list[str]:
    prefetched = getattr(grant, "_prefetched_objects_cache", {})
    if "grant_permissions" in prefetched:
        return sorted(rp.permission.code for rp in grant.grant_permissions.all())
    return grant.permission_codes()


def derive_lifecycle_state(grant, codes=None) -> str:
    """Display state subdividing ``pending`` (D3.5 section 3)."""
    if grant.status != DelegationGrant.Status.PENDING:
        return grant.status
    codes = codes if codes is not None else _permission_codes(grant)
    accepted = grant.accepted_at is not None
    gov_required = bool(sensitive_codes(codes))
    gov_approved = grant.governance_approved_at is not None
    change = getattr(grant, "governance_change", None)
    if (
        gov_required
        and not gov_approved
        and change is not None
        and change.status
        in (
            GovernanceChange.Status.REJECTED,
            GovernanceChange.Status.CANCELLED,
            GovernanceChange.Status.APPLY_FAILED,
        )
    ):
        return f"governance_{change.status}"
    if gov_required and not gov_approved and not accepted:
        return "awaiting_both"
    if gov_required and not gov_approved:
        return "awaiting_governance"
    if not accepted:
        return "awaiting_acceptance"
    if grant.effective_from and grant.effective_from > timezone.now():
        return "awaiting_effective"
    # All recorded conditions hold; activation (incl. live source-authority
    # revalidation) happens in the shared lifecycle service.
    return "awaiting_activation"


def serialize_grant(grant) -> dict:
    codes = _permission_codes(grant)
    scope = grant.scope
    change = getattr(grant, "governance_change", None)
    return {
        "id": str(grant.id),
        "organization_id": str(grant.organization_id) if grant.organization_id else None,
        "delegator_id": str(grant.delegator_id),
        "delegator_email": grant.delegator.email if grant.delegator_id else None,
        "recipient_id": str(grant.recipient_id),
        "recipient_email": grant.recipient.email if grant.recipient_id else None,
        "source_assignment_id": str(grant.source_assignment_id),
        "scope": {
            "type": scope.scope_type,
            "organization_id": str(scope.organization_id) if scope.organization_id else None,
            "unit_id": str(scope.unit_id) if scope.unit_id else None,
            "unit_code": scope.unit.code if scope.unit_id and scope.unit else None,
        },
        "permission_codes": codes,
        "sensitive_permission_codes": sensitive_codes(codes),
        "has_sensitive_permissions": bool(sensitive_codes(codes)),
        "status": grant.status,
        "lifecycle_state": derive_lifecycle_state(grant, codes),
        "acceptance_required": grant.acceptance_required,
        "accepted_by_id": str(grant.accepted_by_id) if grant.accepted_by_id else None,
        "accepted_at": grant.accepted_at.isoformat() if grant.accepted_at else None,
        "governance_change_id": str(grant.governance_change_id)
        if grant.governance_change_id
        else None,
        "governance_status": (
            change.status
            if change is not None and grant.governance_change_id
            else None
        ),
        "governance_approved_by_id": str(grant.governance_approved_by_id)
        if grant.governance_approved_by_id
        else None,
        "governance_approved_at": grant.governance_approved_at.isoformat()
        if grant.governance_approved_at
        else None,
        "suspended_by_id": str(grant.suspended_by_id) if grant.suspended_by_id else None,
        "suspended_at": grant.suspended_at.isoformat() if grant.suspended_at else None,
        "revoked_by_id": str(grant.revoked_by_id) if grant.revoked_by_id else None,
        "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
        "withdrawn_by_id": str(grant.withdrawn_by_id) if grant.withdrawn_by_id else None,
        "withdrawn_at": grant.withdrawn_at.isoformat() if grant.withdrawn_at else None,
        "status_reason": grant.status_reason,
        "effective_from": grant.effective_from.isoformat() if grant.effective_from else None,
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
        "reason": grant.reason,
        "created_by_id": str(grant.created_by_id) if grant.created_by_id else None,
        "version": grant.version,
        "created_at": grant.created_at.isoformat() if grant.created_at else None,
        "updated_at": grant.updated_at.isoformat() if grant.updated_at else None,
    }


def _audit(grant, actor, action, before, after, event_type=None, correlation_id=""):
    # Lifecycle actions are always the actor's own direct actions; explicit
    # NULLs force direct attribution regardless of request context.
    record_audit_event(
        tenant=grant.tenant,
        actor=actor,
        action=action,
        target_type=TARGET_TYPE,
        target_id=grant.id,
        before=before,
        after=after,
        correlation_id=correlation_id,
        source="delegation_lifecycle",
        acting_for_user_id=None,
        delegation_id=None,
        delegation_grant_id=None,
    )
    if event_type:
        enqueue_event(
            tenant=grant.tenant,
            event_type=event_type,
            aggregate_type=TARGET_TYPE,
            aggregate_id=grant.id,
            payload=after or {},
            correlation_id=correlation_id,
        )


def _reload(grant):
    return (
        DelegationGrant.objects.filter(id=grant.id)
        .select_related(
            "delegator", "recipient", "scope", "scope__unit", "governance_change",
            "organization", "source_assignment", "source_assignment__role",
            "source_assignment__scope", "source_assignment__membership",
            "delegator_membership", "recipient_membership",
        )
        .prefetch_related("grant_permissions__permission")
        .get()
    )


def _locked(grant_id, tenant):
    # Lock the bare row first: select_for_update + select_related across
    # nullable FKs is rejected by PostgreSQL (outer-join FOR UPDATE).
    # The held row lock serialises transitions; related objects are then
    # reloaded inside the same transaction.
    locked = (
        DelegationGrant.objects.select_for_update()
        .filter(id=grant_id, tenant=tenant)
        .first()
    )
    if locked is None:
        return None
    locked.refresh_from_db()
    return _reload(locked)


def fetch_grant_for_user(*, tenant, user, grant_id, correlation_id=""):
    """Visible-or-None lookup; read path is side-effect free."""
    grant = (
        DelegationGrant.objects.filter(id=grant_id, tenant=tenant)
        .select_related("delegator", "recipient", "scope", "scope__unit", "governance_change")
        .prefetch_related("grant_permissions__permission")
        .first()
    )
    if grant is None:
        return None
    org_id = grant.organization_id
    with tenant_context(tenant.id, str(org_id) if org_id else None):
        return refresh_grant(grant, correlation_id=correlation_id)


# --- source-authority revalidation -----------------------------------------


def _source_still_valid(grant, now) -> bool:
    """Delegator still holds every subset permission via the source row."""
    source = grant.source_assignment
    if source is None or source.status != RoleAssignment.Status.ACTIVE:
        return False
    if not _active_on(source, now):
        return False
    if source.role.status != RoleAssignment.Status.ACTIVE:
        return False
    if source.membership_id != grant.delegator_membership_id:
        return False
    if not grant.delegator_membership.is_active or not grant.recipient_membership.is_active:
        return False
    source_codes = {
        rp.permission.code for rp in source.role.role_permissions.all()
    }
    codes = _permission_codes(grant)
    if not codes or not set(codes).issubset(source_codes):
        return False
    organization = grant.organization
    org_membership = None
    if organization is not None:
        org_membership = organization_membership_for(
            user=grant.delegator, tenant=grant.tenant, organization=organization
        )
        if org_membership is None:
            return False
        if (
            OrganizationMembership.objects.filter(
                tenant=grant.tenant,
                organization=organization,
                user_id=grant.recipient_id,
                is_active=True,
            ).first()
            is None
        ):
            return False
    target_unit = grant.scope.unit if grant.scope.scope_type == AccessScope.ScopeType.UNIT else None
    for code in codes:
        if not evaluate_authorization(
            user=grant.delegator,
            permission_code=code,
            tenant=grant.tenant,
            organization=organization,
            membership=grant.delegator_membership,
            organization_membership=org_membership,
            target_unit=target_unit,
            include_delegation=False,
        ).allowed:
            return False
    return True


def _activation_blocker(grant, codes, now, *, allow_conversion=False) -> str | None:
    """None when the grant may activate right now, else a short reason."""
    if grant.status != DelegationGrant.Status.PENDING:
        return "not_pending"
    # D3.6b S2: a linked grant can only activate through the atomic
    # conversion path, which also revokes legacy authority under the
    # grant -> conversion -> legacy lock order. Plain D3.5 activation
    # remains blocked while a conversion is linked.
    from platform_core.authorization.models import DelegationConversion

    if not allow_conversion and DelegationConversion.objects.filter(
        resulting_grant_id=grant.id, status=DelegationConversion.Status.LINKED
    ).exists():
        return "awaiting_conversion_activation"
    if grant.acceptance_required and not (
        grant.accepted_at and grant.accepted_by_id == grant.recipient_id
    ):
        return "awaiting_acceptance"
    if sensitive_codes(codes) and grant.governance_approved_at is None:
        return "awaiting_governance"
    if grant.effective_from and grant.effective_from > now:
        return "awaiting_effective"
    if grant.expires_at and grant.expires_at <= now:
        return "expired"
    if not _source_still_valid(grant, now):
        return "source_authority_invalid"
    return None


# --- locked-row internal transitions ----------------------------------------


def _expire_locked(grant, actor, correlation_id="") -> bool:
    # S2: linked conversions are closed only by an explicit operator/action
    # path so grant, provenance and legacy authority cannot diverge on reads.
    from platform_core.authorization.models import DelegationConversion

    if DelegationConversion.objects.filter(
        resulting_grant_id=grant.id, status=DelegationConversion.Status.LINKED
    ).exists():
        return False
    now = timezone.now()
    if grant.status not in (
        DelegationGrant.Status.PENDING,
        DelegationGrant.Status.ACTIVE,
        DelegationGrant.Status.SUSPENDED,
    ):
        return False
    if grant.expires_at and grant.expires_at <= now:
        before = serialize_grant(grant)
        grant.status = DelegationGrant.Status.EXPIRED
        grant.version += 1
        grant.save(update_fields=["status", "version", "updated_at"])
        _audit(
            grant, actor, "authorization.delegation_grant.expired", before,
            serialize_grant(grant), "authorization.delegation_grant.expired",
            correlation_id,
        )
        return True
    return False


def _maybe_activate_locked(grant, actor, correlation_id="") -> bool:
    """Activate a pending grant iff every required condition now holds."""
    if grant.status != DelegationGrant.Status.PENDING:
        return False
    if _activation_blocker(grant, _permission_codes(grant), timezone.now()) is not None:
        return False
    before = serialize_grant(grant)
    grant.status = DelegationGrant.Status.ACTIVE
    grant.version += 1
    grant.save(update_fields=["status", "version", "updated_at"])
    _audit(
        grant, actor, "authorization.delegation_grant.activated", before,
        serialize_grant(grant), "authorization.delegation_grant.activated",
        correlation_id,
    )
    return True


def _maybe_activate_conversion_locked(grant, actor, correlation_id=""):
    from platform_core.authorization.conversion_service import activate_conversion_locked

    return activate_conversion_locked(
        grant=grant, actor=actor, correlation_id=correlation_id
    )


def refresh_grant(grant, actor=None, correlation_id=""):
    """Read-only refresh.

    ADR-030 D3.6b S2 prohibits reads/refresh from activating, expiring,
    revoking or closing grants/conversions. Mutations occur only through
    explicit lifecycle actions; scheduler-driven mutation is deferred to a
    separately approved slice.
    """
    return _reload(grant)


def _check_expected(grant, expected_version):
    if expected_version is not None and expected_version != grant.version:
        raise _err(
            "version_conflict", "Delegation grant was modified concurrently.", 409
        )


def _expire_committed(grant_id, tenant, actor, correlation_id="") -> bool:
    """Expire (committed) before a transition so a 409 rejection does not
    roll back the expiry audit trail."""
    with transaction.atomic():
        grant = _locked(grant_id, tenant)
        if grant is None:
            return False
        return _expire_locked(grant, actor, correlation_id)


def _transition(grant_id, tenant, actor, expected_version, verb, reason="", correlation_id=""):
    """Shared locked transition for accept/suspend/reactivate/revoke/withdraw."""
    if _expire_committed(grant_id, tenant, actor, correlation_id):
        raise _err("expired", "Delegation grant has expired.", 409)
    with transaction.atomic():
        grant = _locked(grant_id, tenant)
        if grant is None:
            raise _err("not_found", "Delegation grant was not found in the active tenant.", 404)
        _check_expected(grant, expected_version)
        now = timezone.now()
        before = serialize_grant(grant)
        if verb == "accept":
            if str(grant.recipient_id) != str(actor.id):
                raise _err("forbidden", "Only the intended recipient can accept this grant.", 403)
            if not grant.recipient_membership.is_active:
                raise _err("invalid_recipient", "Recipient membership is no longer active.", 409)
            if grant.organization_id and OrganizationMembership.objects.filter(
                tenant=tenant, organization_id=grant.organization_id,
                user=actor, is_active=True,
            ).first() is None:
                raise _err(
                    "invalid_recipient",
                    "Recipient is no longer an organization member.",
                    409,
                )
            if grant.status == DelegationGrant.Status.ACTIVE and grant.accepted_at:
                return serialize_grant(grant)  # idempotent repeat acceptance
            if grant.status != DelegationGrant.Status.PENDING:
                raise _err(
                    "invalid_state",
                    f"Grant in state '{grant.status}' cannot be accepted.",
                    409,
                )
            if grant.accepted_at and grant.accepted_by_id == grant.recipient_id:
                # Idempotent: acceptance already recorded; activation is
                # (re)evaluated but no duplicate audit/version churn.
                _maybe_activate_locked(grant, actor, correlation_id)
                _maybe_activate_conversion_locked(grant, actor, correlation_id)
                return serialize_grant(_reload(grant))
            grant.accepted_by = actor
            grant.accepted_at = now
            grant.version += 1
            grant.save(update_fields=["accepted_by", "accepted_at", "version", "updated_at"])
            _audit(
                grant, actor, "authorization.delegation_grant.accepted", before,
                serialize_grant(grant), "authorization.delegation_grant.accepted",
                correlation_id,
            )
            _maybe_activate_locked(grant, actor, correlation_id)
            _maybe_activate_conversion_locked(grant, actor, correlation_id)
            return serialize_grant(_reload(grant))
        if verb == "withdraw":
            if str(grant.recipient_id) != str(actor.id):
                raise _err("forbidden", "Only the recipient can withdraw this grant.", 403)
            if grant.status not in (
                DelegationGrant.Status.PENDING,
                DelegationGrant.Status.ACTIVE,
                DelegationGrant.Status.SUSPENDED,
            ):
                raise _err(
                    "invalid_state",
                    f"Grant in state '{grant.status}' cannot be withdrawn.",
                    409,
                )
            from platform_core.authorization.conversion_service import close_conversion_locked

            linked = close_conversion_locked(
                grant=grant,
                actor=actor,
                reason=reason or "Withdrawn by recipient.",
                grant_status=DelegationGrant.Status.WITHDRAWN,
                revoke_legacy=False,
                correlation_id=correlation_id,
            )
            if linked is not None:
                return serialize_grant(_reload(grant))
            grant.status = DelegationGrant.Status.WITHDRAWN
            grant.withdrawn_by = actor
            grant.withdrawn_at = now
            grant.status_reason = reason or "Withdrawn by recipient."
            grant.version += 1
            grant.save(update_fields=[
                "status", "withdrawn_by", "withdrawn_at",
                "status_reason", "version", "updated_at",
            ])
            _audit(
                grant, actor, "authorization.delegation_grant.withdrawn", before,
                serialize_grant(grant), "authorization.delegation_grant.withdrawn",
                correlation_id,
            )
            return serialize_grant(_reload(grant))
        # Administrative actions (suspend / reactivate / revoke) are gated
        # by the direct-only delegation.manage permission at the API layer.
        if verb == "suspend":
            if grant.status != DelegationGrant.Status.ACTIVE:
                raise _err(
                    "invalid_state",
                    f"Only active grants can be suspended (current: '{grant.status}').",
                    409,
                )
            grant.status = DelegationGrant.Status.SUSPENDED
            grant.suspended_by = actor
            grant.suspended_at = now
            grant.status_reason = reason
            grant.version += 1
            grant.save(
                update_fields=[
                    "status", "suspended_by", "suspended_at", "status_reason",
                    "version", "updated_at",
                ]
            )
            _audit(
                grant, actor, "authorization.delegation_grant.suspended", before,
                serialize_grant(grant), "authorization.delegation_grant.suspended",
                correlation_id,
            )
            return serialize_grant(_reload(grant))
        if verb == "reactivate":
            if grant.status != DelegationGrant.Status.SUSPENDED:
                raise _err(
                    "invalid_state",
                    f"Only suspended grants can be reactivated (current: '{grant.status}').",
                    409,
                )
            blocker = _activation_blocker(
                _pending_view(grant), _permission_codes(grant), now
            )
            if blocker is not None:
                raise _err(
                    "invalid_state",
                    f"Grant cannot be reactivated: {blocker}.",
                    409,
                )
            grant.status = DelegationGrant.Status.ACTIVE
            grant.version += 1
            grant.save(update_fields=["status", "version", "updated_at"])
            _audit(
                grant, actor, "authorization.delegation_grant.reactivated", before,
                serialize_grant(grant), "authorization.delegation_grant.reactivated",
                correlation_id,
            )
            return serialize_grant(_reload(grant))
        if verb == "revoke":
            if grant.status not in (
                DelegationGrant.Status.PENDING,
                DelegationGrant.Status.ACTIVE,
                DelegationGrant.Status.SUSPENDED,
            ):
                raise _err(
                    "invalid_state",
                    f"Grant in state '{grant.status}' cannot be revoked.",
                    409,
                )
            from platform_core.authorization.conversion_service import close_conversion_locked

            linked = close_conversion_locked(
                grant=grant,
                actor=actor,
                reason=reason or "Administratively revoked.",
                grant_status=DelegationGrant.Status.REVOKED,
                revoke_legacy=True,
                correlation_id=correlation_id,
            )
            if linked is not None:
                return serialize_grant(_reload(grant))
            return _revoke_locked(
                grant, actor, reason, before,
                "authorization.delegation_grant.revoked",
                "authorization.delegation_grant.revoked", correlation_id,
            )
        raise _err("invalid_state", f"Unknown transition '{verb}'.", 400)


def _pending_view(grant):
    """A suspended grant evaluated as if pending (acceptance/governance and
    source validity are unchanged by suspension)."""
    grant.status = DelegationGrant.Status.PENDING
    return grant


def _revoke_locked(grant, actor, reason, before, action, event_type, correlation_id):
    grant.status = DelegationGrant.Status.REVOKED
    grant.revoked_by = actor
    grant.revoked_at = timezone.now()
    grant.status_reason = reason
    grant.version += 1
    grant.save(
        update_fields=[
            "status", "revoked_by", "revoked_at", "status_reason", "version", "updated_at",
        ]
    )
    _audit(
        grant, actor, action, before, serialize_grant(grant), event_type, correlation_id,
    )
    return serialize_grant(_reload(grant))


def accept_grant(*, tenant, actor, grant_id, expected_version=None, correlation_id=""):
    return _transition(
        grant_id, tenant, actor, expected_version, "accept",
        correlation_id=correlation_id,
    )


def withdraw_grant(*, tenant, actor, grant_id, expected_version=None, reason="", correlation_id=""):
    return _transition(
        grant_id, tenant, actor, expected_version, "withdraw",
        reason=reason, correlation_id=correlation_id,
    )


def suspend_grant(*, tenant, actor, grant_id, reason, expected_version=None, correlation_id=""):
    return _transition(
        grant_id, tenant, actor, expected_version, "suspend",
        reason=reason, correlation_id=correlation_id,
    )


def reactivate_grant(*, tenant, actor, grant_id, expected_version=None, correlation_id=""):
    return _transition(
        grant_id, tenant, actor, expected_version, "reactivate", correlation_id=correlation_id
    )


def revoke_grant(*, tenant, actor, grant_id, reason, expected_version=None, correlation_id=""):
    return _transition(
        grant_id, tenant, actor, expected_version, "revoke",
        reason=reason, correlation_id=correlation_id,
    )


# --- creation -----------------------------------------------------------------


def _validation_error(exc: ValidationError):
    if hasattr(exc, "message_dict"):
        details = {k: list(v) for k, v in exc.message_dict.items()}
    else:
        details = {"non_field_errors": list(exc.messages)}
    return _err("validation_error", "Delegation grant validation failed.", 400, details)


def create_grant(
    *,
    actor,
    delegator_membership,
    tenant,
    recipient_membership_id,
    source_assignment_id,
    scope_type,
    organization_id=None,
    unit_id=None,
    session_organization_id=None,
    permission_codes,
    reason,
    effective_from=None,
    expires_at,
    correlation_id="",
):
    """Create a pending grant; sensitive subsets also propose Tier-2.

    Returns ``(serialized_grant, governance_change_or_None)``. The actor
    must be the delegator (direct ``delegation.manage`` is enforced at
    the API layer); tenant, actor, source authority and sensitive
    classification are all derived server-side.
    """
    if not (reason or "").strip():
        raise _err("reason_required", "A reason is required for delegation grants.")
    if str(delegator_membership.user_id) != str(actor.id):
        raise _err("forbidden", "The delegator must be the authenticated actor.", 403)
    if scope_type == AccessScope.ScopeType.SELF:
        raise _err("invalid_scope", "Self scope cannot be delegated.")
    now = timezone.now()
    effective_from = effective_from or now
    codes = sorted(set(permission_codes or []))
    if not codes:
        raise _err("validation_error", "An explicit permission subset is required.")
    for code in codes:
        definition = PERMISSIONS.get(code)
        if definition is None or definition.is_platform:
            raise _err("validation_error", f"Unknown or platform permission: {code}")

    session_org = str(session_organization_id) if session_organization_id else None
    with tenant_context(tenant.id, session_org):
        recipient_membership = (
            TenantMembership.objects.filter(
                id=recipient_membership_id, tenant=tenant, is_active=True
            )
            .select_related("user")
            .first()
        )
        if recipient_membership is None:
            raise _err("invalid_recipient", "Recipient is not an active tenant member.")
        if str(recipient_membership.user_id) == str(actor.id):
            raise _err("invalid_recipient", "Self-delegation is prohibited.")
        source_assignment = (
            RoleAssignment.objects.filter(
                id=source_assignment_id,
                tenant=tenant,
                membership=delegator_membership,
                status=RoleAssignment.Status.ACTIVE,
            )
            .select_related("role", "scope", "scope__unit", "membership")
            .prefetch_related("role__role_permissions__permission")
            .first()
        )
        if source_assignment is None:
            raise _err(
                "invalid_source_assignment",
                "Source assignment was not found for the delegator.",
            )
        if source_assignment.role.status != source_assignment.role.Status.ACTIVE:
            raise _err("invalid_source_assignment", "Source role is not active.")
        if not _active_on(source_assignment, now):
            raise _err("invalid_source_assignment", "Source assignment is not currently effective.")

        # Resolve the requested (source-or-narrower) scope server-side.
        scope = None
        organization = None
        unit = None
        if scope_type == AccessScope.ScopeType.TENANT:
            scope = ensure_scope(tenant, AccessScope.ScopeType.TENANT)
        elif scope_type == AccessScope.ScopeType.ORGANIZATION:
            if not organization_id:
                raise _err("invalid_scope", "Organization scope requires an organization.")
            organization = Organization.objects.filter(
                id=organization_id, tenant=tenant, status=Organization.Status.ACTIVE
            ).first()
            if organization is None:
                raise _err("invalid_organization", "Organization is not active in the tenant.")
            with tenant_context(tenant.id, str(organization.id)):
                scope = ensure_scope(
                    tenant, AccessScope.ScopeType.ORGANIZATION, organization
                )
        elif scope_type == AccessScope.ScopeType.UNIT:
            unit_org_id = organization_id or session_organization_id
            if not unit_org_id:
                raise _err("invalid_scope", "Unit scope requires an organization context.")
            with tenant_context(tenant.id, str(unit_org_id)):
                unit = OrganizationalUnit.objects.filter(
                    id=unit_id, tenant=tenant
                ).first()
            if unit is None:
                raise _err("invalid_scope", "Unit was not found in the active tenant.")
            if unit.status != OrganizationalUnit.Status.ACTIVE:
                raise _err("invalid_scope", "Unit is not active.")
            if organization_id and str(unit.organization_id) != str(organization_id):
                raise _err("invalid_scope", "Unit does not belong to the named organization.")
            organization = unit.organization
            if organization.status != Organization.Status.ACTIVE:
                raise _err("invalid_organization", "Organization is not active in the tenant.")
            with tenant_context(tenant.id, str(organization.id)):
                scope = ensure_scope(tenant, AccessScope.ScopeType.UNIT, unit=unit)
        else:
            raise _err("invalid_scope", f"Unsupported scope type: {scope_type}")
        organization = scope.organization
        org_context = str(organization.id) if organization else None

    with tenant_context(tenant.id, org_context), transaction.atomic():
        delegator_org_membership = None
        if organization is not None:
            delegator_org_membership = organization_membership_for(
                user=actor, tenant=tenant, organization=organization
            )
            if delegator_org_membership is None:
                raise _err(
                    "invalid_source_assignment",
                    "Delegator is not an active member of the organization.",
                )
            if OrganizationMembership.objects.filter(
                tenant=tenant, organization=organization,
                user=recipient_membership.user, is_active=True,
            ).first() is None:
                raise _err(
                    "invalid_recipient",
                    "Recipient is not an active member of the organization.",
                )
        # Explicit subset must be held through the source role, and the
        # delegator must still hold each code at the grant scope under
        # current direct rules (no delegated authority involved).
        source_role_codes = {
            rp.permission.code for rp in source_assignment.role.role_permissions.all()
        }
        if not set(codes).issubset(source_role_codes):
            raise _err(
                "validation_error",
                "Permission subset exceeds the source assignment.",
                400,
                {"permission_codes": sorted(set(codes) - source_role_codes)},
            )
        # Model-level invariants (incl. source-or-narrower scope) are
        # validated before the direct-authority evaluation so malformed
        # grants report 400 rather than a downstream 403.
        grant = DelegationGrant(
            tenant=tenant,
            organization=organization,
            delegator=actor,
            delegator_membership=delegator_membership,
            recipient=recipient_membership.user,
            recipient_membership=recipient_membership,
            source_assignment=source_assignment,
            scope=scope,
            status=DelegationGrant.Status.PENDING,
            acceptance_required=True,
            effective_from=effective_from,
            expires_at=expires_at,
            reason=reason.strip(),
            created_by=actor,
        )
        try:
            grant.full_clean()
        except ValidationError as exc:
            raise _validation_error(exc) from exc
        target_unit = unit
        for code in codes:
            if not evaluate_authorization(
                user=actor,
                permission_code=code,
                tenant=tenant,
                organization=organization,
                membership=delegator_membership,
                organization_membership=delegator_org_membership,
                target_unit=target_unit,
                include_delegation=False,
            ).allowed:
                raise _err(
                    "privilege_escalation_blocked",
                    f"Delegator does not currently hold '{code}' at the requested scope.",
                    403,
                )
        # Deliberate duplicate handling: an identical live grant conflicts.
        candidates = (
            DelegationGrant.objects.filter(
                tenant=tenant,
                delegator=actor,
                recipient=recipient_membership.user,
                source_assignment=source_assignment,
                scope=scope,
                status__in=[
                    DelegationGrant.Status.PENDING,
                    DelegationGrant.Status.ACTIVE,
                    DelegationGrant.Status.SUSPENDED,
                ],
            )
            .prefetch_related("grant_permissions__permission")
        )
        for candidate in candidates:
            if set(_permission_codes(candidate)) == set(codes):
                raise _err(
                    "duplicate_grant",
                    "An identical delegation grant is already in flight or active.",
                    409,
                )
        grant.save()
        permissions = list(Permission.objects.filter(code__in=codes))
        DelegationGrantPermission.objects.bulk_create(
            [
                DelegationGrantPermission(tenant=tenant, grant=grant, permission=p)
                for p in permissions
            ]
        )
        try:
            grant.validate_permission_subset()
        except ValidationError as exc:
            raise _validation_error(exc) from exc
        grant = _reload(grant)
        serialized = serialize_grant(grant)
        _audit(
            grant, actor, "authorization.delegation_grant.create", None, serialized,
            "authorization.delegation_grant.created", correlation_id,
        )
        change = None
        sensitive = sensitive_codes(codes)
        if sensitive:
            snapshot = {
                "grant_id": str(grant.id),
                "delegator_id": str(actor.id),
                "recipient_id": str(recipient_membership.user_id),
                "source_assignment_id": str(source_assignment.id),
                "scope_id": str(scope.id),
                "permission_codes": codes,
                "sensitive_permission_codes": sensitive,
                "organization_id": str(organization.id) if organization else None,
                "effective_from": effective_from.isoformat(),
                "expires_at": expires_at.isoformat(),
                "grant_version": grant.version,
            }
            change = propose_change(
                tenant=tenant,
                organization=organization,
                change_type=GovernanceChange.ChangeType.DELEGATION_GRANT,
                target_type=TARGET_TYPE,
                target_id=grant.id,
                before=None,
                after=snapshot,
                reason=reason.strip(),
                maker=actor,
                expected_version=grant.version,
            )
            grant.governance_change = change
            grant.save(update_fields=["governance_change", "updated_at"])
            grant = _reload(grant)
            _audit(
                grant, actor, "authorization.delegation_grant.submit_governance",
                None, serialize_grant(grant),
                "authorization.delegation_grant.submitted_for_governance",
                correlation_id,
            )
        return serialize_grant(_reload(grant)), change


# --- governance application ---------------------------------------------------


def apply_governance_approval(change: GovernanceChange, actor) -> dict:
    """Apply an approved delegation_grant change (called from
    ``governance.apply_change`` inside its transaction). Locks the grant,
    verifies the material snapshot still matches (acceptance after the
    proposal is legitimate and does not change material fields), records
    the approval, then activates only if acceptance also holds. Linked
    conversions use the S2 atomic conversion activation path."""
    after = change.after or {}
    grant_id = after.get("grant_id") or change.target_id
    grant = _locked(grant_id, change.tenant)
    if grant is None:
        raise _err("not_found", "Delegation grant was not found.", 404)
    # Material-integrity check: the approved content must be the content
    # still on the row. Lifecycle-only changes (acceptance) are allowed.
    codes = _permission_codes(grant)
    mismatches = []
    if sorted(after.get("permission_codes") or []) != codes:
        mismatches.append("permission_codes")
    if str(grant.scope_id) != str(after.get("scope_id")):
        mismatches.append("scope_id")
    if str(grant.source_assignment_id) != str(after.get("source_assignment_id")):
        mismatches.append("source_assignment_id")
    if str(grant.delegator_id) != str(after.get("delegator_id")):
        mismatches.append("delegator_id")
    if str(grant.recipient_id) != str(after.get("recipient_id")):
        mismatches.append("recipient_id")
    if grant.effective_from.isoformat() != after.get("effective_from"):
        mismatches.append("effective_from")
    if grant.expires_at.isoformat() != after.get("expires_at"):
        mismatches.append("expires_at")
    if mismatches:
        raise _err(
            "version_conflict",
            "Delegation grant changed materially after this proposal.",
            409,
        )
    if grant.status != DelegationGrant.Status.PENDING:
        raise _err(
            "invalid_state",
            f"Grant in state '{grant.status}' cannot be governance-approved.",
            409,
        )
    if _expire_locked(grant, actor):
        raise _err("expired", "Delegation grant has expired.", 409)
    target_unit = (
        grant.scope.unit
        if grant.scope.scope_type == AccessScope.ScopeType.UNIT
        else None
    )
    if not _grantable_for(actor, change.tenant, grant.organization, codes, target_unit=target_unit):
        raise _err(
            "privilege_escalation_blocked",
            "Checker cannot grant all proposed permissions.",
            403,
        )
    before = serialize_grant(grant)
    grant.governance_change = change
    grant.governance_approved_by = actor
    grant.governance_approved_at = timezone.now()
    grant.version += 1
    grant.save(
        update_fields=[
            "governance_change", "governance_approved_by", "governance_approved_at",
            "version", "updated_at",
        ]
    )
    _audit(
        grant, actor, "authorization.delegation_grant.approved", before,
        serialize_grant(grant), "authorization.delegation_grant.approved",
    )
    _maybe_activate_locked(grant, actor)
    _maybe_activate_conversion_locked(grant, actor)
    # An expired linked conversion is closed atomically by the explicit
    # governance-application path; the GovernanceChange must not be
    # reported as successfully APPLIED in that case.
    from platform_core.authorization.models import DelegationConversion

    conversion = DelegationConversion.objects.filter(
        resulting_grant_id=grant.id
    ).first()
    if (
        grant.status == DelegationGrant.Status.EXPIRED
        and conversion is not None
        and conversion.status == DelegationConversion.Status.CLOSED
    ):
        change.status = GovernanceChange.Status.APPLY_FAILED
        change.failure_reason = (
            "expired: preserved delegation window expired before conversion activation"
        )
        change.version += 1
        change.save(
            update_fields=["status", "failure_reason", "version", "updated_at"]
        )
    return serialize_grant(_reload(grant))
