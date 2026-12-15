"""Deny-by-default authorization decisions for tenant and platform actions.

D2 (ADR-029): unit scopes + per-permission inheritance + sensitive
boundaries, evaluated against a *server-resolved* target unit. Legacy
delegation-derived grants remain in tenant calculations for backward
compatibility (ADR-030 defect, redesign deferred to D3) but are always
tagged ``legacy_delegation`` by the explain path -- never silently
presented as direct grants, and D2 creates no delegations.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.utils import timezone

from platform_core.authorization.models import Delegation, RoleAssignment
from platform_core.authorization.registry import (
    PERMISSIONS,
    PLATFORM_PERMISSION_CODES,
    get_permission,
)
from platform_core.identity.models import OrganizationMembership, PlatformAdminAssignment


@dataclass(frozen=True)
class AuthorizationDecision:
    allowed: bool
    reason: str
    permission: str
    role_codes: tuple[str, ...] = ()
    assignment_ids: tuple[str, ...] = ()
    matched_scopes: tuple[str, ...] = field(default_factory=tuple)
    source_kind: str = ""
    inherited: bool = False
    target_unit_id: str = ""
    boundary_unit_ids: tuple[str, ...] = field(default_factory=tuple)
    matched_scope_types: tuple[str, ...] = field(default_factory=tuple)
    # D3.2 acting-as attribution. Populated only when the * sole*
    # authorizing grants came through a legacy delegation (see
    # evaluate_authorization). Empty for direct/platform/denied decisions.
    delegation_id: str = ""
    acting_for_user_id: str = ""


@dataclass(frozen=True)
class GrantInfo:
    assignment: object
    definition: object
    source_kind: str = "direct"
    exact: bool = True
    inherited: bool = False
    boundary_unit_ids: tuple = field(default_factory=tuple)
    boundary_blocked: bool = False
    delegation_id: str = ""
    delegation_created_at: object = None
    delegating_user_id: str = ""


def _active_on(instance, now) -> bool:
    if getattr(instance, "status", "") not in {"active", ""}:
        return False
    if instance.effective_from and instance.effective_from > now:
        return False
    if instance.effective_to and instance.effective_to <= now:
        return False
    return True


def _ancestors(target_unit, organization_id, now, cache):
    key = (str(target_unit.id), str(organization_id), str(now))
    if key not in cache:
        from platform_core.organizations.structure_service import ancestor_ids

        cache[key] = ancestor_ids(target_unit.id, organization_id, now)
    return cache[key]


def boundary_path_ids(scope_unit_id, target_unit, organization_id, now=None, cache=None):
    """Boundary-flagged units on path scope(excl)->target(incl), target first.

    Snapshot evidence for audit (PO 4.2): decisions retain this path rather
    than depending on today's boolean alone.
    """
    from platform_core.organizations.models import OrganizationalUnit

    cache = cache if cache is not None else {}
    now = now or timezone.now()
    chain = [target_unit.id]
    for ancestor_id in _ancestors(target_unit, organization_id, now, cache):
        if str(ancestor_id) == str(scope_unit_id):
            break
        chain.append(ancestor_id)
    rows = OrganizationalUnit.objects.filter(id__in=chain, sensitive_boundary=True)
    flagged = {str(row.id) for row in rows}
    return tuple(str(u) for u in chain if str(u) in flagged)


def _scope_grant(scope, definition, organization_id, target_unit=None, now=None, cache=None):
    """Return (allowed, exact, inherited, boundary_ids, boundary_blocked)."""
    cache = cache if cache is not None else {}
    now = now or timezone.now()
    st = scope.scope_type
    if st == scope.ScopeType.TENANT:
        if definition.requires_organization and not organization_id:
            return (False, True, False, (), False)
        return (True, True, False, (), False)
    if st == scope.ScopeType.ORGANIZATION:
        ok = bool(
            definition.requires_organization
            and organization_id
            and str(scope.organization_id) == str(organization_id)
        )
        return (ok, True, False, (), False)
    if st == scope.ScopeType.UNIT:
        if not definition.requires_organization:
            return (False, True, False, (), False)
        if not organization_id or target_unit is None or scope.unit_id is None:
            return (False, True, False, (), False)
        unit = scope.unit
        if unit is None or unit.status != "active":
            return (False, True, False, (), False)
        if str(unit.organization_id) != str(organization_id):
            return (False, True, False, (), False)
        if str(scope.organization_id) != str(organization_id):
            return (False, True, False, (), False)
        if str(target_unit.organization_id) != str(organization_id):
            return (False, True, False, (), False)
        if getattr(target_unit, "status", "active") != "active":
            return (False, True, False, (), False)
        if str(unit.id) == str(target_unit.id):
            return (True, True, False, (), False)
        ancestors = _ancestors(target_unit, organization_id, now, cache)
        if str(unit.id) not in ancestors:
            return (False, True, False, (), False)
        policy = getattr(definition, "inheritance", None) or "none"
        if policy == "none":
            return (False, False, True, (), False)
        if policy == "read" and not definition.is_read_only:
            return (False, False, True, (), False)
        if policy == "manage" and definition.is_read_only:
            return (False, False, True, (), False)
        boundary_ids = boundary_path_ids(unit.id, target_unit, organization_id, now, cache)
        if definition.is_sensitive and boundary_ids:
            return (False, False, True, boundary_ids, True)
        return (True, False, True, boundary_ids, False)
    return (False, True, False, (), False)


def _scope_allows(scope, definition, organization_id, target_unit=None, now=None) -> bool:
    return _scope_grant(scope, definition, organization_id, target_unit, now)[0]


def _tenant_membership_valid(membership, tenant, user) -> bool:
    return bool(
        membership
        and membership.is_active
        and tenant
        and user
        and str(membership.user_id) == str(user.id)
        and str(membership.tenant_id) == str(tenant.id)
    )


def _organization_membership_valid(organization_membership, tenant, organization, user) -> bool:
    return bool(
        organization_membership
        and organization_membership.is_active
        and tenant
        and organization
        and user
        and str(organization_membership.user_id) == str(user.id)
        and str(organization_membership.tenant_id) == str(tenant.id)
        and str(organization_membership.organization_id) == str(organization.id)
    )


def _platform_admin_codes(user, now) -> set:
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    assignments = PlatformAdminAssignment.objects.filter(
        user=user, status=PlatformAdminAssignment.Status.ACTIVE
    )
    codes = set()
    for assignment in assignments:
        if not _active_on(assignment, now):
            continue
        if assignment.role == PlatformAdminAssignment.Role.PLATFORM_ADMIN:
            codes.update(PLATFORM_PERMISSION_CODES)
        elif assignment.role == PlatformAdminAssignment.Role.SUPPORT:
            codes.add("platform.support.access")
    return codes


def _collect_grants(
    *,
    membership,
    tenant,
    organization,
    organization_membership,
    user,
    now,
    target_unit=None,
    include_delegation=True,
) -> dict:
    """permission code -> list[GrantInfo] (direct, plus legacy delegation)."""
    grants: dict[str, list[GrantInfo]] = {}
    cache: dict = {}
    organization_id = organization.id if organization else None

    def consider(assignment, source_kind, delegation=None):
        if not _active_on(assignment, now):
            return
        if assignment.role.status != assignment.role.Status.ACTIVE:
            return
        if assignment.role.organization_id and (
            not organization or str(assignment.role.organization_id) != str(organization.id)
        ):
            return
        for role_permission in assignment.role.role_permissions.all():
            definition = get_permission(role_permission.permission.code)
            if definition is None or definition.is_platform:
                continue
            allowed, exact, inherited, boundary_ids, blocked = _scope_grant(
                assignment.scope, definition, organization_id, target_unit, now, cache
            )
            if not allowed:
                continue
            if definition.requires_organization and not _organization_membership_valid(
                organization_membership, tenant, organization, user
            ):
                continue
            grants.setdefault(definition.code, []).append(
                GrantInfo(
                    assignment=assignment,
                    definition=definition,
                    source_kind=source_kind,
                    exact=exact,
                    inherited=inherited,
                    boundary_unit_ids=boundary_ids,
                    boundary_blocked=blocked,
                    delegation_id=str(delegation.id) if delegation else "",
                    delegation_created_at=delegation.created_at if delegation else None,
                    delegating_user_id=(
                        str(delegation.from_assignment.membership.user_id) if delegation else ""
                    ),
                )
            )

    assignments = (
        RoleAssignment.objects.filter(
            tenant=tenant, membership=membership, status=RoleAssignment.Status.ACTIVE
        )
        .select_related("role", "scope", "scope__unit")
        .prefetch_related("role__role_permissions__permission")
    )
    for assignment in assignments:
        consider(assignment, "direct")

    if include_delegation:
        delegations = (
            Delegation.objects.filter(
                tenant=tenant, to_membership=membership, status=Delegation.Status.ACTIVE
            )
            .select_related(
                "from_assignment__role",
                "from_assignment__scope",
                "from_assignment__membership",
            )
            .prefetch_related("from_assignment__role__role_permissions__permission")
        )
        for delegation in delegations:
            source = delegation.from_assignment
            if not _active_on(delegation, now) or not _active_on(source, now):
                continue
            if source.status != RoleAssignment.Status.ACTIVE:
                continue
            consider(source, "legacy_delegation", delegation=delegation)
    return grants


def _tenant_grants(
    *, user, membership, tenant, organization_membership, organization, now, target_unit=None
):
    """Back-compat wrapper: permission code -> assignments granting it."""
    collected = _collect_grants(
        membership=membership,
        tenant=tenant,
        organization=organization,
        organization_membership=organization_membership,
        user=user,
        now=now,
        target_unit=target_unit,
    )
    return {code: [g.assignment for g in infos] for code, infos in collected.items()}


def evaluate_authorization(
    *,
    user,
    permission_code: str,
    tenant=None,
    organization=None,
    membership=None,
    organization_membership=None,
    now=None,
    target_unit=None,
    include_delegation: bool = True,
) -> AuthorizationDecision:
    """target_unit must be server-resolved from the domain record; never
    a client-supplied scope target (ADR-029).

    ``include_delegation=False`` (D3.1) excludes legacy delegation-derived
    grants: governance/role-management authority must come from direct (or
    legitimately inherited direct) assignments only. The legacy evaluator
    path itself is preserved for backward compatibility pending D3's
    DelegationGrant redesign (ADR-030).
    """
    now = now or timezone.now()
    definition = PERMISSIONS.get(permission_code)
    if definition is None:
        return AuthorizationDecision(False, "unknown_permission", permission_code)
    if user is None or not getattr(user, "is_authenticated", False):
        return AuthorizationDecision(False, "not_authenticated", permission_code)
    if not getattr(user, "is_active", True):
        return AuthorizationDecision(False, "inactive_user", permission_code)
    if definition.is_platform:
        codes = _platform_admin_codes(user, now)
        if permission_code in codes:
            return AuthorizationDecision(
                True, "platform_grant", permission_code, source_kind="platform"
            )
        return AuthorizationDecision(False, "platform_permission_required", permission_code)
    if not _tenant_membership_valid(membership, tenant, user):
        return AuthorizationDecision(False, "tenant_membership_required", permission_code)
    if definition.requires_organization:
        if organization is None:
            return AuthorizationDecision(False, "organization_context_required", permission_code)
        if not _organization_membership_valid(organization_membership, tenant, organization, user):
            return AuthorizationDecision(False, "organization_membership_required", permission_code)
    grants = _collect_grants(
        membership=membership,
        tenant=tenant,
        organization=organization,
        organization_membership=organization_membership,
        user=user,
        now=now,
        target_unit=target_unit,
        include_delegation=include_delegation,
    )
    matching = grants.get(permission_code, [])
    target_id = str(target_unit.id) if target_unit is not None else ""
    if not matching:
        return AuthorizationDecision(
            False, "permission_not_granted", permission_code, target_unit_id=target_id
        )
    kinds = {g.source_kind for g in matching}
    # D3.2 deterministic attribution policy: delegation is attributed only
    # when *every* authorizing grant came through legacy delegation. If any
    # direct grant also suffices (including "mixed"), the action is recorded
    # as direct -- the system cannot establish which source justified it, so
    # it must not claim delegation was used. Among delegation-only grants the
    # earliest (created_at, id) delegation wins deterministically.
    delegation_id = ""
    acting_for_user_id = ""
    if kinds == {"legacy_delegation"}:
        candidates = [g for g in matching if g.delegation_id]
        if candidates:
            chosen = min(candidates, key=lambda g: (g.delegation_created_at, g.delegation_id))
            delegation_id = chosen.delegation_id
            acting_for_user_id = chosen.delegating_user_id
    return AuthorizationDecision(
        True,
        "role_grant",
        permission_code,
        role_codes=tuple(sorted({g.assignment.role.code for g in matching})),
        assignment_ids=tuple(sorted({str(g.assignment.id) for g in matching})),
        matched_scopes=tuple(
            sorted({str(g.assignment.scope_id) for g in matching if g.assignment.scope_id})
        ),
        source_kind="direct"
        if kinds == {"direct"}
        else "legacy_delegation"
        if kinds == {"legacy_delegation"}
        else "mixed",
        inherited=any(g.inherited for g in matching),
        target_unit_id=target_id,
        boundary_unit_ids=tuple(sorted({b for g in matching for b in g.boundary_unit_ids})),
        matched_scope_types=tuple(sorted({g.assignment.scope.scope_type for g in matching})),
        delegation_id=delegation_id,
        acting_for_user_id=acting_for_user_id,
    )


def granted_tenant_permission_codes(
    *,
    user,
    tenant,
    membership,
    organization=None,
    organization_membership=None,
    now=None,
    target_unit=None,
    include_delegation: bool = True,
) -> set:
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    if not _tenant_membership_valid(membership, tenant, user):
        return set()
    now = now or timezone.now()
    grants = _collect_grants(
        membership=membership,
        tenant=tenant,
        organization=organization,
        organization_membership=organization_membership,
        user=user,
        now=now,
        target_unit=target_unit,
        include_delegation=include_delegation,
    )
    return set(grants)


def explain_grants(
    *,
    user,
    tenant,
    membership,
    organization=None,
    organization_membership=None,
    now=None,
    target_unit=None,
) -> dict:
    """Read-only grant explanation for effective-access inspection (D2.5).

    Includes legacy delegation grants -- tagged, never hidden (PO 4.4).
    """
    now = now or timezone.now()
    grants = _collect_grants(
        membership=membership,
        tenant=tenant,
        organization=organization,
        organization_membership=organization_membership,
        user=user,
        now=now,
        target_unit=target_unit,
        include_delegation=True,
    )
    rows = []
    for code in sorted(grants):
        for g in grants[code]:
            scope = g.assignment.scope
            rows.append(
                {
                    "permission_code": code,
                    "source_kind": g.source_kind,
                    "legacy_delegation": g.source_kind == "legacy_delegation",
                    "assignment_id": str(g.assignment.id),
                    "role_code": g.assignment.role.code,
                    "scope_type": scope.scope_type,
                    "organization_id": str(scope.organization_id)
                    if scope.organization_id
                    else None,
                    "unit_id": str(scope.unit_id) if scope.unit_id else None,
                    "unit_code": scope.unit.code if scope.unit_id and scope.unit else None,
                    "exact": g.exact,
                    "inherited": g.inherited,
                    "inheritance": getattr(g.definition, "inheritance", "none"),
                    "is_sensitive": g.definition.is_sensitive,
                    "boundary_unit_ids": list(g.boundary_unit_ids),
                    "boundary_blocked": g.boundary_blocked,
                }
            )
    return {"grants": rows, "permission_codes": sorted(grants)}


def granted_platform_permission_codes(user, now=None) -> set:
    return _platform_admin_codes(user, now or timezone.now())


def grantable_permission_codes(
    *, user, tenant, membership, organization=None, now=None, target_unit=None
) -> set:
    """Permissions the actor may grant, from direct assignments only.

    Pre-D2 semantics preserved: tenant-scope holdings grant their codes
    org-wide; organization-scope holdings count only for that
    organization. Without a target unit, unit-scoped holdings are
    excluded (conservative for org-wide role creation); with a
    server-resolved target unit they count only within policy.
    Legacy delegation never confers grantable rights.
    """
    if not _tenant_membership_valid(membership, tenant, user):
        return set()
    now = now or timezone.now()
    codes: set = set()
    cache: dict = {}
    assignments = (
        RoleAssignment.objects.filter(
            tenant=tenant, membership=membership, status=RoleAssignment.Status.ACTIVE
        )
        .select_related("role", "scope", "scope__unit")
        .prefetch_related("role__role_permissions__permission")
    )
    for assignment in assignments:
        if not _active_on(assignment, now):
            continue
        if assignment.role.status != assignment.role.Status.ACTIVE:
            continue
        scope = assignment.scope
        if scope.scope_type == scope.ScopeType.TENANT:
            pass
        elif (
            organization is not None
            and scope.scope_type == scope.ScopeType.ORGANIZATION
            and str(scope.organization_id) == str(organization.id)
        ):
            pass
        elif (
            target_unit is not None
            and scope.scope_type == scope.ScopeType.UNIT
            and str(scope.organization_id) == str(target_unit.organization_id)
        ):
            # Fall through to per-permission policy check below.
            pass
        else:
            continue
        for role_permission in assignment.role.role_permissions.all():
            definition = get_permission(role_permission.permission.code)
            if definition is None or definition.is_platform:
                continue
            if scope.scope_type == scope.ScopeType.UNIT:
                allowed, *_ = _scope_grant(
                    scope,
                    definition,
                    target_unit.organization_id,
                    target_unit,
                    now,
                    cache,
                )
                if not allowed:
                    continue
            codes.add(definition.code)
    return codes


def user_has_action(
    user,
    action: str,
    tenant=None,
    organization=None,
    membership=None,
    organization_membership=None,
    target_unit=None,
    include_delegation: bool = True,
) -> bool:
    return evaluate_authorization(
        user=user,
        permission_code=action,
        tenant=tenant,
        organization=organization,
        membership=membership,
        organization_membership=organization_membership,
        target_unit=target_unit,
        include_delegation=include_delegation,
    ).allowed


def organization_membership_for(*, user, tenant, organization):
    return OrganizationMembership.objects.filter(
        user=user, tenant=tenant, organization=organization, is_active=True
    ).first()
