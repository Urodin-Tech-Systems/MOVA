"""Read-only approver resolvers for D4.3 workflow simulation.

Resolvers query the existing Platform Core assignment, reporting-line and role
records at an explicit ``as_of`` instant. They never create or mutate records,
call external services, or substitute a different resolver when the configured
rule has no match. Ambiguity is reported instead of choosing a person.

Resolution uses only existing relationships:

* ``unit_manager`` - active ``manager``, then ``acting_manager``, then
  ``deputy_manager`` ``UnitAssignment`` on the transaction unit; optionally
  walks the effective-dated placement ancestors nearest-first.
* ``requester_manager`` - active solid ``ReportingLine`` for the requester.
* ``role_holder`` - active holder of a tenant/organisation role code whose
  assignment scope is the tenant or the simulation organisation. Roles are
  permission bundles only; this resolver never grants or implies monetary
  authority.
* ``functional_lead`` - active ``functional_lead`` ``UnitAssignment`` on the
  transaction unit.

Resolved approvers must be active users with active tenant and organisation
memberships. No result is invented or substituted when none matches.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db.models import Q

from platform_core.authorization.models import AccessScope, Role, RoleAssignment
from platform_core.identity.models import (
    OrganizationMembership,
    ReportingLine,
    TenantMembership,
    UnitAssignment,
)
from platform_core.organizations.models import OrganizationalUnit
from platform_core.organizations.structure_service import placement_at
from platform_core.workflow.validation import SUPPORTED_RESOLVER_TYPES

RESOLVED = "resolved"
NO_MATCH = "no_match"
AMBIGUOUS = "ambiguous"
INSUFFICIENT_CONTEXT = "insufficient_context"
UNSUPPORTED = "unsupported"
INVALID = "invalid"
NOT_EVALUATED = "not_evaluated"

MANAGER_KINDS = (
    UnitAssignment.Kind.MANAGER,
    UnitAssignment.Kind.ACTING_MANAGER,
    UnitAssignment.Kind.DEPUTY_MANAGER,
)


@dataclass(frozen=True)
class Approver:
    """One resolved approver. No email address or other unnecessary data."""

    user_id: UUID
    display_name: str
    source: str
    source_id: UUID | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": str(self.user_id),
            "display_name": self.display_name,
            "source": self.source,
            "source_id": str(self.source_id) if self.source_id else None,
        }


@dataclass(frozen=True)
class ResolverResult:
    status: str
    approvers: tuple[Approver, ...] = ()
    detail: str | None = None
    matched_unit_id: UUID | None = None
    matched_kind: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "approvers": [approver.as_dict() for approver in self.approvers],
            "detail": self.detail,
            "matched_unit_id": str(self.matched_unit_id) if self.matched_unit_id else None,
            "matched_kind": self.matched_kind,
        }


def resolve_group_resolver(
    *,
    resolver: Mapping[str, Any],
    tenant_id: UUID,
    organization_id: UUID,
    transaction_unit_id: UUID | None,
    requester_user_id: UUID,
    as_of: datetime,
) -> ResolverResult:
    """Resolve one approval-group resolver without side effects."""

    if (
        not isinstance(as_of, datetime)
        or as_of.tzinfo is None
        or as_of.utcoffset() is None
    ):
        return ResolverResult(
            status=INVALID,
            detail="as_of must be a timezone-aware datetime.",
        )
    if not isinstance(resolver, Mapping):
        return ResolverResult(
            status=INVALID,
            detail="Resolver definition must be an object.",
        )
    resolver_type = resolver.get("type")
    if not isinstance(resolver_type, str) or not resolver_type:
        return ResolverResult(
            status=INVALID,
            detail="Resolver type is required.",
        )
    if resolver_type not in SUPPORTED_RESOLVER_TYPES:
        return ResolverResult(
            status=UNSUPPORTED,
            detail=f"Resolver type {resolver_type!r} is not supported by D4.3.",
        )
    if resolver_type == "unit_manager":
        ancestor_fallback = resolver.get("ancestor_fallback", False)
        if not isinstance(ancestor_fallback, bool):
            return ResolverResult(
                status=INVALID,
                detail="ancestor_fallback must be a boolean.",
            )
        return _resolve_unit_manager(
            tenant_id=tenant_id,
            organization_id=organization_id,
            unit_id=transaction_unit_id,
            ancestor_fallback=ancestor_fallback,
            as_of=as_of,
        )
    if resolver_type == "requester_manager":
        return _resolve_requester_manager(
            tenant_id=tenant_id,
            organization_id=organization_id,
            requester_user_id=requester_user_id,
            as_of=as_of,
        )
    if resolver_type == "role_holder":
        return _resolve_role_holder(
            tenant_id=tenant_id,
            organization_id=organization_id,
            role_code=resolver.get("role_code"),
            as_of=as_of,
        )
    return _resolve_functional_lead(
        tenant_id=tenant_id,
        organization_id=organization_id,
        unit_id=transaction_unit_id,
        as_of=as_of,
    )


def _ancestor_units(
    unit_id: UUID,
    organization_id: UUID,
    as_of: datetime,
) -> list[UUID]:
    """Return placement ancestors nearest-first using a deterministic walk."""

    ancestors: list[UUID] = []
    seen = {str(unit_id)}
    current = unit_id
    for _ in range(1000):
        placement = placement_at(current, as_of)
        if (
            placement is None
            or placement.organization_id != organization_id
            or placement.parent_unit_id is None
        ):
            break
        parent = placement.parent_unit_id
        if str(parent) in seen:
            break
        seen.add(str(parent))
        ancestors.append(parent)
        current = parent
    return ancestors


def _unit_exists(unit_id: UUID, tenant_id: UUID, organization_id: UUID) -> bool:
    return OrganizationalUnit.objects.filter(
        id=unit_id,
        tenant_id=tenant_id,
        organization_id=organization_id,
    ).exists()


def _active_member_ids(user_ids, tenant_id: UUID, organization_id: UUID) -> set[UUID]:
    ids = set(user_ids)
    if not ids:
        return set()
    tenant_ids = set(
        TenantMembership.objects.filter(
            tenant_id=tenant_id,
            user_id__in=ids,
            is_active=True,
        ).values_list("user_id", flat=True)
    )
    organization_ids = set(
        OrganizationMembership.objects.filter(
            tenant_id=tenant_id,
            organization_id=organization_id,
            user_id__in=ids,
            is_active=True,
        ).values_list("user_id", flat=True)
    )
    return tenant_ids & organization_ids


def _active_assignments(
    unit_id: UUID,
    tenant_id: UUID,
    organization_id: UUID,
    kind: str,
    as_of: datetime,
):
    return (
        UnitAssignment.objects.filter(
            tenant_id=tenant_id,
            organization_id=organization_id,
            unit_id=unit_id,
            kind=kind,
            status=UnitAssignment.Status.ACTIVE,
            user__is_active=True,
            valid_from__lte=as_of,
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=as_of))
        .select_related("user")
        .order_by("id")
    )


def _approvers_from_assignments(
    assignments,
    *,
    source: str,
    tenant_id: UUID,
    organization_id: UUID,
) -> tuple[Approver, ...]:
    by_user: dict[UUID, Approver] = {}
    for assignment in assignments:
        if assignment.user_id in by_user:
            continue
        by_user[assignment.user_id] = Approver(
            user_id=assignment.user_id,
            display_name=assignment.user.full_name or "",
            source=source,
            source_id=assignment.id,
        )
    active_ids = _active_member_ids(by_user, tenant_id, organization_id)
    return tuple(
        sorted(
            (approver for approver in by_user.values() if approver.user_id in active_ids),
            key=lambda approver: str(approver.user_id),
        )
    )


def _manager_tier_on_unit(
    *,
    unit_id: UUID,
    tenant_id: UUID,
    organization_id: UUID,
    as_of: datetime,
) -> tuple[str, tuple[Approver, ...], str, str | None] | None:
    for kind in MANAGER_KINDS:
        assignments = list(
            _active_assignments(unit_id, tenant_id, organization_id, kind, as_of)
        )
        approvers = _approvers_from_assignments(
            assignments,
            source="unit_assignment",
            tenant_id=tenant_id,
            organization_id=organization_id,
        )
        if len(approvers) == 1:
            return RESOLVED, approvers, kind, None
        if len(approvers) > 1:
            return (
                AMBIGUOUS,
                (),
                kind,
                f"More than one active {kind} covers the transaction unit.",
            )
    return None


def _resolve_unit_manager(
    *,
    tenant_id: UUID,
    organization_id: UUID,
    unit_id: UUID | None,
    ancestor_fallback: bool,
    as_of: datetime,
) -> ResolverResult:
    if unit_id is None:
        return ResolverResult(
            status=INSUFFICIENT_CONTEXT,
            detail="unit_manager requires transaction.unit_id.",
        )
    if not _unit_exists(unit_id, tenant_id, organization_id):
        return ResolverResult(
            status=INSUFFICIENT_CONTEXT,
            detail="The transaction unit does not belong to the simulation organisation.",
        )

    match = _manager_tier_on_unit(
        unit_id=unit_id,
        tenant_id=tenant_id,
        organization_id=organization_id,
        as_of=as_of,
    )
    if match is not None:
        status, approvers, kind, detail = match
        return ResolverResult(
            status=status,
            approvers=approvers,
            detail=detail,
            matched_unit_id=unit_id,
            matched_kind=kind,
        )

    if not ancestor_fallback:
        return ResolverResult(
            status=NO_MATCH,
            detail="No active unit manager covers the transaction unit.",
            matched_unit_id=unit_id,
        )

    for ancestor_uuid in _ancestor_units(unit_id, organization_id, as_of):
        if not _unit_exists(ancestor_uuid, tenant_id, organization_id):
            continue
        match = _manager_tier_on_unit(
            unit_id=ancestor_uuid,
            tenant_id=tenant_id,
            organization_id=organization_id,
            as_of=as_of,
        )
        if match is not None:
            status, approvers, kind, detail = match
            return ResolverResult(
                status=status,
                approvers=approvers,
                detail=detail or "Resolved through ancestor fallback.",
                matched_unit_id=ancestor_uuid,
                matched_kind=kind,
            )
    return ResolverResult(
        status=NO_MATCH,
        detail="No active unit manager covers the transaction unit or its ancestors.",
        matched_unit_id=unit_id,
    )


def _resolve_requester_manager(
    *,
    tenant_id: UUID,
    organization_id: UUID,
    requester_user_id: UUID,
    as_of: datetime,
) -> ResolverResult:
    lines = list(
        ReportingLine.objects.filter(
            tenant_id=tenant_id,
            organization_id=organization_id,
            user_id=requester_user_id,
            line_type=ReportingLine.LineType.SOLID,
            status=ReportingLine.Status.ACTIVE,
            manager__is_active=True,
            valid_from__lte=as_of,
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=as_of))
        .select_related("manager")
        .order_by("id")
    )
    managers: dict[UUID, Approver] = {}
    for line in lines:
        if line.manager_id in managers:
            continue
        managers[line.manager_id] = Approver(
            user_id=line.manager_id,
            display_name=line.manager.full_name or "",
            source="reporting_line",
            source_id=line.id,
        )
    active_ids = _active_member_ids(managers, tenant_id, organization_id)
    approvers = tuple(
        sorted(
            (approver for approver in managers.values() if approver.user_id in active_ids),
            key=lambda approver: str(approver.user_id),
        )
    )
    if len(approvers) == 1:
        return ResolverResult(status=RESOLVED, approvers=approvers)
    if len(approvers) > 1:
        return ResolverResult(
            status=AMBIGUOUS,
            detail="More than one active solid reporting line covers the requester.",
        )
    return ResolverResult(
        status=NO_MATCH,
        detail="No active solid reporting line covers the requester.",
    )


def _resolve_role_holder(
    *,
    tenant_id: UUID,
    organization_id: UUID,
    role_code: Any,
    as_of: datetime,
) -> ResolverResult:
    if not isinstance(role_code, str) or not role_code:
        return ResolverResult(
            status=INVALID,
            detail="role_holder requires a role_code.",
        )

    role = (
        Role.objects.filter(
            tenant_id=tenant_id,
            organization_id=organization_id,
            code=role_code,
            status=Role.Status.ACTIVE,
        )
        .order_by("id")
        .first()
    )
    if role is None:
        role = (
            Role.objects.filter(
                tenant_id=tenant_id,
                organization__isnull=True,
                code=role_code,
                status=Role.Status.ACTIVE,
            )
            .order_by("id")
            .first()
        )
    if role is None:
        return ResolverResult(
            status=NO_MATCH,
            detail=f"No active role with code {role_code!r} exists in the organisation.",
        )

    assignments = list(
        RoleAssignment.objects.filter(
            tenant_id=tenant_id,
            role=role,
            status=RoleAssignment.Status.ACTIVE,
            membership__is_active=True,
            membership__tenant_id=tenant_id,
            membership__user__is_active=True,
        )
        .filter(Q(effective_from__isnull=True) | Q(effective_from__lte=as_of))
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=as_of))
        .filter(
            Q(
                scope__scope_type=AccessScope.ScopeType.TENANT,
                scope__tenant_id=tenant_id,
            )
            | Q(
                scope__scope_type=AccessScope.ScopeType.ORGANIZATION,
                scope__tenant_id=tenant_id,
                scope__organization_id=organization_id,
            )
        )
        .select_related("membership__user", "scope")
        .order_by("id")
    )
    holders: dict[UUID, Approver] = {}
    for assignment in assignments:
        user = assignment.membership.user
        if user.id in holders:
            continue
        holders[user.id] = Approver(
            user_id=user.id,
            display_name=user.full_name or "",
            source="role_assignment",
            source_id=assignment.id,
        )
    active_ids = _active_member_ids(holders, tenant_id, organization_id)
    approvers = tuple(
        sorted(
            (approver for approver in holders.values() if approver.user_id in active_ids),
            key=lambda approver: str(approver.user_id),
        )
    )
    if not approvers:
        return ResolverResult(
            status=NO_MATCH,
            detail=f"No active holder of role {role_code!r} exists in the organisation.",
        )
    return ResolverResult(status=RESOLVED, approvers=approvers)


def _resolve_functional_lead(
    *,
    tenant_id: UUID,
    organization_id: UUID,
    unit_id: UUID | None,
    as_of: datetime,
) -> ResolverResult:
    if unit_id is None:
        return ResolverResult(
            status=INSUFFICIENT_CONTEXT,
            detail="functional_lead requires transaction.unit_id.",
        )
    if not _unit_exists(unit_id, tenant_id, organization_id):
        return ResolverResult(
            status=INSUFFICIENT_CONTEXT,
            detail="The transaction unit does not belong to the simulation organisation.",
        )
    assignments = list(
        _active_assignments(
            unit_id,
            tenant_id,
            organization_id,
            UnitAssignment.Kind.FUNCTIONAL_LEAD,
            as_of,
        )
    )
    approvers = _approvers_from_assignments(
        assignments,
        source="unit_assignment",
        tenant_id=tenant_id,
        organization_id=organization_id,
    )
    if approvers:
        return ResolverResult(
            status=RESOLVED,
            approvers=approvers,
            matched_unit_id=unit_id,
            matched_kind=UnitAssignment.Kind.FUNCTIONAL_LEAD,
        )
    return ResolverResult(
        status=NO_MATCH,
        detail="No active functional lead covers the transaction unit.",
        matched_unit_id=unit_id,
    )
