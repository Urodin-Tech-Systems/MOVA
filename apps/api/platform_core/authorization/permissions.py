"""Deny-by-default authorization primitives.

Action-level permissions are enforced server-side. The frontend is never the
source of authorization decisions.
"""

from __future__ import annotations

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from platform_core.audit.service import set_acting_context
from platform_core.authorization.services import (
    evaluate_authorization,
)
from platform_core.authorization.services import (
    user_has_action as user_has_action,
)
from platform_core.tenants.context import tenant_context

ACTION_TENANT_READ = "tenant.read"
ACTION_ORGANIZATION_READ = "organization.read"
ACTION_ORGANIZATION_UPDATE = "organization.update"
ACTION_SITE_READ = "organization.site.read"
ACTION_SITE_CREATE = "organization.site.create"
ACTION_STRUCTURE_READ = "organization.structure.read"
ACTION_STRUCTURE_MANAGE = "organization.structure.manage"
ACTION_UNIT_ASSIGNMENT_READ = "organization.unit_assignment.read"
ACTION_UNIT_ASSIGNMENT_MANAGE = "organization.unit_assignment.manage"
ACTION_ROLE_READ = "authorization.role.read"
ACTION_ROLE_MANAGE = "authorization.role.manage"
ACTION_ASSIGNMENT_READ = "authorization.assignment.read"
ACTION_ASSIGNMENT_MANAGE = "authorization.assignment.manage"
ACTION_DELEGATION_READ = "authorization.delegation.read"
ACTION_DELEGATION_MANAGE = "authorization.delegation.manage"
ACTION_WORKFLOW_DEFINITION_READ = "workflow.definition.read"
ACTION_WORKFLOW_DEFINITION_MANAGE = "workflow.definition.manage"


class HasTenantContext(BasePermission):
    message = "A verified tenant context is required."

    def has_permission(self, request, view) -> bool:
        return getattr(request, "tenant", None) is not None


class HasActionPermission(BasePermission):
    """Check an action code declared on the view as `required_action`."""

    message = "You do not have permission to perform this action."

    def has_permission(self, request, view) -> bool:
        action = getattr(view, "required_action", None)
        if callable(action):
            action = action(request)
        if not action:
            return False

        tenant = getattr(request, "tenant", None)
        organization = getattr(request, "organization", None)
        if getattr(request, "organization_context_error", ""):
            raise PermissionDenied("The organization selector is invalid for this user.")

        if tenant is None:
            return False

        with tenant_context(tenant.id, organization.id if organization else None):
            # Server-resolved target unit (ADR-029): a view may declare
            # ``target_unit_resolver(request)`` returning the unit derived
            # from the fetched domain record -- never a client scope.
            resolver = getattr(view, "target_unit_resolver", None)
            target_unit = resolver(request) if callable(resolver) else None
            # D3.1: governance/role-management views set
            # ``direct_authorization_only`` so legacy delegation-derived
            # grants can never confer management authority.
            include_delegation = not getattr(view, "direct_authorization_only", False)
            decision = evaluate_authorization(
                user=request.user,
                permission_code=action,
                tenant=tenant,
                organization=organization,
                membership=getattr(request, "tenant_membership", None),
                organization_membership=getattr(request, "organization_membership", None),
                target_unit=target_unit,
                include_delegation=include_delegation,
            )
        # D3.2: stamp request-scoped acting-as attribution from the server
        # decision (nesting the audit contextvar). For direct-only views and
        # any direct-sufficient decision this is (None, None), so delegated
        # authority can never be mis-recorded as direct on the paths the
        # evaluator actually authorized through delegation. Clients cannot
        # influence this value. ActingContextMiddleware resets it finally.
        request._acting_context_token = set_acting_context(
            decision.delegation_id or None,
            decision.acting_for_user_id or None,
            decision.delegation_grant_id or None,
        )
        return decision.allowed
