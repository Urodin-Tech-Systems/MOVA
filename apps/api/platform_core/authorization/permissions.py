"""Deny-by-default authorization primitives.

Action-level permissions are enforced server-side. The frontend is never the
source of authorization decisions.
"""
from __future__ import annotations

from rest_framework.permissions import BasePermission

# Initial action registry. Expanded per domain in later phases.
ACTION_TENANT_READ = "tenant.read"
ACTION_SITE_READ = "organization.site.read"
ACTION_SITE_CREATE = "organization.site.create"


class HasTenantContext(BasePermission):
    message = "A verified tenant context is required."

    def has_permission(self, request, view) -> bool:
        return getattr(request, "tenant", None) is not None


class HasActionPermission(BasePermission):
    """Check an action code declared on the view as `required_action`."""

    message = "You do not have permission to perform this action."

    def has_permission(self, request, view) -> bool:
        action = getattr(view, "required_action", None)
        if not action:
            return False
        return user_has_action(request.user, action, getattr(request, "tenant", None))


def user_has_action(user, action: str, tenant=None) -> bool:
    """Deny by default.

    The full role/permission/scope engine is Phase 1. Until then only an
    explicitly authorised platform superuser passes, and only through the
    Django admin boundary, not ordinary API calls.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    return False
