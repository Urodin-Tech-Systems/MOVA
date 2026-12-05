"""Deny-by-default authorization decisions for tenant and platform actions."""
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


def _active_on(instance, now) -> bool:
    if getattr(instance, "status", "") not in {"active", ""}:
        return False
    if instance.effective_from and instance.effective_from > now:
        return False
    if instance.effective_to and instance.effective_to <= now:
        return False
    return True


def _scope_allows(scope, definition, organization_id) -> bool:
    if definition.requires_organization:
        if not organization_id:
            return False
        if scope.scope_type == scope.ScopeType.TENANT:
            return True
        return (
            scope.scope_type == scope.ScopeType.ORGANIZATION
            and str(scope.organization_id) == str(organization_id)
        )
    return scope.scope_type == scope.ScopeType.TENANT


def _tenant_membership_valid(membership, tenant, user) -> bool:
    return bool(
        membership
        and membership.is_active
        and tenant
        and user
        and str(membership.user_id) == str(user.id)
        and str(membership.tenant_id) == str(tenant.id)
    )


def _organization_membership_valid(
    organization_membership, tenant, organization, user
) -> bool:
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


def _platform_admin_codes(user, now) -> set[str]:
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    assignments = PlatformAdminAssignment.objects.filter(
        user=user, status=PlatformAdminAssignment.Status.ACTIVE
    )
    codes: set[str] = set()
    for assignment in assignments:
        if not _active_on(assignment, now):
            continue
        if assignment.role == PlatformAdminAssignment.Role.PLATFORM_ADMIN:
            codes.update(PLATFORM_PERMISSION_CODES)
        elif assignment.role == PlatformAdminAssignment.Role.SUPPORT:
            codes.add("platform.support.access")
    return codes


def _tenant_grants(
    *,
    user,
    membership,
    tenant,
    organization_membership,
    organization,
    now,
) -> dict[str, list[RoleAssignment]]:
    """Return permission code -> assignments/delegations that grant it."""
    grants: dict[str, list[RoleAssignment]] = {}

    assignments = (
        RoleAssignment.objects.filter(
            tenant=tenant,
            membership=membership,
            status=RoleAssignment.Status.ACTIVE,
        )
        .select_related("role", "scope")
        .prefetch_related("role__role_permissions__permission")
    )
    for assignment in assignments:
        if not _active_on(assignment, now):
            continue
        if assignment.role.status != assignment.role.Status.ACTIVE:
            continue
        if assignment.role.organization_id and (
            not organization
            or str(assignment.role.organization_id) != str(organization.id)
        ):
            continue
        for role_permission in assignment.role.role_permissions.all():
            definition = get_permission(role_permission.permission.code)
            if definition is None or definition.is_platform:
                continue
            organization_id = organization.id if organization else None
            if not _scope_allows(assignment.scope, definition, organization_id):
                continue
            if definition.requires_organization and not _organization_membership_valid(
                organization_membership, tenant, organization, user
            ):
                continue
            grants.setdefault(definition.code, []).append(assignment)

    delegations = (
        Delegation.objects.filter(
            tenant=tenant,
            to_membership=membership,
            status=Delegation.Status.ACTIVE,
        )
        .select_related("from_assignment__role", "from_assignment__scope")
        .prefetch_related("from_assignment__role__role_permissions__permission")
    )
    for delegation in delegations:
        source = delegation.from_assignment
        if not _active_on(delegation, now) or not _active_on(source, now):
            continue
        if source.status != RoleAssignment.Status.ACTIVE:
            continue
        if source.role.status != source.role.Status.ACTIVE:
            continue
        for role_permission in source.role.role_permissions.all():
            definition = get_permission(role_permission.permission.code)
            if definition is None or definition.is_platform:
                continue
            source_organization_id = organization.id if organization else None
            if not _scope_allows(source.scope, definition, source_organization_id):
                continue
            if definition.requires_organization and not _organization_membership_valid(
                organization_membership, tenant, organization, user
            ):
                continue
            grants.setdefault(definition.code, []).append(source)

    return grants


def evaluate_authorization(
    *,
    user,
    permission_code: str,
    tenant=None,
    organization=None,
    membership=None,
    organization_membership=None,
    now=None,
) -> AuthorizationDecision:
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
            return AuthorizationDecision(True, "platform_grant", permission_code)
        return AuthorizationDecision(False, "platform_permission_required", permission_code)

    if not _tenant_membership_valid(membership, tenant, user):
        return AuthorizationDecision(False, "tenant_membership_required", permission_code)
    if definition.requires_organization:
        if organization is None:
            return AuthorizationDecision(False, "organization_context_required", permission_code)
        if not _organization_membership_valid(
            organization_membership, tenant, organization, user
        ):
            return AuthorizationDecision(
                False, "organization_membership_required", permission_code
            )

    grants = _tenant_grants(
        user=user,
        membership=membership,
        tenant=tenant,
        organization_membership=organization_membership,
        organization=organization,
        now=now,
    )
    matching = grants.get(permission_code, [])
    if not matching:
        return AuthorizationDecision(False, "permission_not_granted", permission_code)

    return AuthorizationDecision(
        True,
        "role_grant",
        permission_code,
        role_codes=tuple(sorted({item.role.code for item in matching})),
        assignment_ids=tuple(sorted({str(item.id) for item in matching})),
        matched_scopes=tuple(
            sorted({str(item.scope_id) for item in matching if getattr(item, "scope_id", None)})
        ),
    )


def granted_tenant_permission_codes(
    *,
    user,
    tenant,
    membership,
    organization=None,
    organization_membership=None,
    now=None,
) -> set[str]:
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    if not _tenant_membership_valid(membership, tenant, user):
        return set()
    now = now or timezone.now()
    grants = _tenant_grants(
        user=user,
        membership=membership,
        tenant=tenant,
        organization_membership=organization_membership,
        organization=organization,
        now=now,
    )
    return set(grants)


def granted_platform_permission_codes(user, now=None) -> set[str]:
    return _platform_admin_codes(user, now or timezone.now())


def grantable_permission_codes(
    *, user, tenant, membership, organization=None, now=None
) -> set[str]:
    """Permissions the actor may grant, based on roles they hold directly."""
    if not _tenant_membership_valid(membership, tenant, user):
        return set()
    now = now or timezone.now()
    codes: set[str] = set()
    assignments = (
        RoleAssignment.objects.filter(
            tenant=tenant,
            membership=membership,
            status=RoleAssignment.Status.ACTIVE,
        )
        .select_related("role", "scope")
        .prefetch_related("role__role_permissions__permission")
    )
    for assignment in assignments:
        if not _active_on(assignment, now):
            continue
        if assignment.role.status != assignment.role.Status.ACTIVE:
            continue
        if assignment.scope.scope_type == assignment.scope.ScopeType.TENANT:
            pass
        elif (
            organization is not None
            and assignment.scope.scope_type == assignment.scope.ScopeType.ORGANIZATION
            and str(assignment.scope.organization_id) == str(organization.id)
        ):
            pass
        else:
            continue
        for role_permission in assignment.role.role_permissions.all():
            definition = get_permission(role_permission.permission.code)
            if definition is not None and not definition.is_platform:
                codes.add(definition.code)
    return codes


def user_has_action(
    user,
    action: str,
    tenant=None,
    organization=None,
    membership=None,
    organization_membership=None,
) -> bool:
    return evaluate_authorization(
        user=user,
        permission_code=action,
        tenant=tenant,
        organization=organization,
        membership=membership,
        organization_membership=organization_membership,
    ).allowed


def organization_membership_for(
    *, user, tenant, organization
) -> OrganizationMembership | None:
    return OrganizationMembership.objects.filter(
        user=user,
        tenant=tenant,
        organization=organization,
        is_active=True,
    ).first()
