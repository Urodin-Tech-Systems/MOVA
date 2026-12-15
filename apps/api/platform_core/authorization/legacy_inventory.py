"""Read-only inventory/classification of legacy Delegation rows (D3.3).

Legacy delegations grant the source role's *entire* bundle (ADR-030
defect). This module only *classifies* them to support a later controlled
conversion decision: it never creates DelegationGrants, never mutates
legacy rows, and is safe to re-run (read-only SELECTs, deterministic
ordering). Output contains IDs and permission codes only -- no emails,
names, secrets, or other personal data.

Classifications (first match wins, in this order):
- ``revoked``: status is revoked.
- ``expired``: effective_to at/before now.
- ``invalid_source``: source/membership/scope authority missing or
  inconsistent (tenant mismatches, self-delegation, source assignment
  suspended/revoked/expired or role archived, recipient/delegator not a
  member of the scope organization when the scope is organization-bound).
- ``ambiguous``: scope cannot be mapped to a DelegationGrant scope
  (``self`` scope, or unit scope whose unit organization is inconsistent).
- ``unsafe_permission_set``: the legacy bundle cannot be represented
  safely as an explicit subset (empty bundle, unknown/platform codes).
- ``valid_requires_governance``: otherwise valid, but the bundle contains
  sensitive permissions, so conversion would need Tier-2 approval.
- ``valid``: representable as an explicit subset under ADR-030 rules.
"""

from __future__ import annotations

from django.utils import timezone

VALID = "valid"
VALID_REQUIRES_GOVERNANCE = "valid_requires_governance"
REVOKED = "revoked"
EXPIRED = "expired"
INVALID_SOURCE = "invalid_source"
AMBIGUOUS = "ambiguous"
UNSAFE_PERMISSION_SET = "unsafe_permission_set"

CLASSIFICATIONS = (
    VALID,
    VALID_REQUIRES_GOVERNANCE,
    REVOKED,
    EXPIRED,
    INVALID_SOURCE,
    AMBIGUOUS,
    UNSAFE_PERMISSION_SET,
)


def _iso(value):
    return value.isoformat() if value else None


def classify_legacy_delegations(now=None) -> dict:
    """Return {generated_at, total, counts, records}. Read-only."""
    from platform_core.authorization.models import Delegation
    from platform_core.authorization.registry import PERMISSIONS
    from platform_core.identity.models import OrganizationMembership

    now = now or timezone.now()
    records = []
    counts = {name: 0 for name in CLASSIFICATIONS}
    delegations = (
        Delegation.objects.select_related(
            "tenant",
            "from_assignment__role",
            "from_assignment__scope",
            "from_assignment__membership",
            "to_membership",
        )
        .prefetch_related("from_assignment__role__role_permissions__permission")
        .order_by("tenant_id", "created_at", "id")
    )
    for delegation in delegations:
        reasons: list[str] = []
        source = delegation.from_assignment
        scope = source.scope if source else None
        delegator_id = source.membership.user_id if source else None
        recipient_id = delegation.to_membership.user_id if delegation.to_membership else None
        permission_codes = sorted(
            {
                rp.permission.code
                for rp in source.role.role_permissions.all()
            }
        ) if source else []

        classification: str | None = None
        if delegation.status == Delegation.Status.REVOKED:
            classification = REVOKED
            reasons.append("legacy_status_revoked")
        elif delegation.effective_to and delegation.effective_to <= now:
            classification = EXPIRED
            reasons.append("effective_window_ended")
        else:
            invalid: list[str] = []
            if source is None:
                invalid.append("missing_source_assignment")
            else:
                if delegation.tenant_id != source.tenant_id:
                    invalid.append("source_assignment_tenant_mismatch")
                if delegation.tenant_id != delegation.to_membership.tenant_id:
                    invalid.append("recipient_membership_tenant_mismatch")
                if delegation.tenant_id != source.membership.tenant_id:
                    invalid.append("delegator_membership_tenant_mismatch")
                if delegator_id and recipient_id and delegator_id == recipient_id:
                    invalid.append("self_delegation")
                if source.status != "active":
                    invalid.append(f"source_assignment_{source.status}")
                elif source.effective_to and source.effective_to <= now:
                    invalid.append("source_assignment_expired")
                elif source.effective_from and source.effective_from > now:
                    invalid.append("source_assignment_not_yet_effective")
                if source.role.status != "active":
                    invalid.append("source_role_not_active")
                if scope is not None and scope.tenant_id != delegation.tenant_id:
                    invalid.append("scope_tenant_mismatch")
                if source.role.organization_id and scope is not None and (
                    scope.organization_id != source.role.organization_id
                ):
                    invalid.append("scope_organization_mismatch_with_role")
                if scope is not None and scope.organization_id:
                    recipient_member = OrganizationMembership.objects.filter(
                        tenant_id=delegation.tenant_id,
                        organization_id=scope.organization_id,
                        user_id=recipient_id,
                        is_active=True,
                    ).exists()
                    if not recipient_member:
                        invalid.append("recipient_not_member_of_scope_organization")
            if invalid:
                classification = INVALID_SOURCE
                reasons.extend(invalid)
            elif scope is not None and scope.scope_type == "self":
                classification = AMBIGUOUS
                reasons.append("self_scope_not_mappable")
            elif (
                scope is not None
                and scope.scope_type == "unit"
                and scope.unit_id
                and scope.unit.organization_id != scope.organization_id
            ):
                classification = AMBIGUOUS
                reasons.append("unit_scope_organization_inconsistent")
            # tenant-scoped source assignments are valid for conversion
            elif not permission_codes:
                classification = UNSAFE_PERMISSION_SET
                reasons.append("empty_permission_bundle")
            elif any(
                code not in PERMISSIONS or PERMISSIONS[code].is_platform
                for code in permission_codes
            ):
                classification = UNSAFE_PERMISSION_SET
                reasons.append("unknown_or_platform_permission_in_bundle")
            elif any(PERMISSIONS[code].is_sensitive for code in permission_codes):
                classification = VALID_REQUIRES_GOVERNANCE
                reasons.append("contains_sensitive_permissions_requires_tier2")
            else:
                classification = VALID
            if (
                classification in (VALID, VALID_REQUIRES_GOVERNANCE)
                and delegation.effective_from
                and delegation.effective_from > now
            ):
                reasons.append("not_yet_effective")
        counts[classification] += 1
        records.append(
            {
                "legacy_id": str(delegation.id),
                "classification": classification,
                "reasons": reasons,
                "tenant_id": str(delegation.tenant_id),
                "delegator_user_id": str(delegator_id) if delegator_id else None,
                "recipient_user_id": str(recipient_id) if recipient_id else None,
                "source_assignment_id": str(source.id) if source else None,
                "permission_codes": permission_codes,
                "contains_sensitive_permissions": any(
                    code in PERMISSIONS and PERMISSIONS[code].is_sensitive
                    for code in permission_codes
                ),
                "scope": {
                    "scope_type": scope.scope_type if scope else None,
                    "organization_id": (
                        str(scope.organization_id)
                        if scope and scope.organization_id
                        else None
                    ),
                    "unit_id": str(scope.unit_id) if scope and scope.unit_id else None,
                },
                "status": delegation.status,
                "effective_from": _iso(delegation.effective_from),
                "effective_to": _iso(delegation.effective_to),
                "created_at": _iso(delegation.created_at),
            }
        )
    return {
        "generated_at": _iso(now),
        "total": len(records),
        "counts": counts,
        "records": records,
    }
