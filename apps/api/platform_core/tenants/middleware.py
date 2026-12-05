"""Resolve tenant and organization context from verified identity and membership.

Client-supplied selectors are never trusted. They are accepted only when they
match an active membership for the authenticated user. Organization context is
explicit for commands; a single organization may be selected implicitly for
safe reads.
"""
from __future__ import annotations

import logging
import uuid

from platform_core.tenants.context import tenant_context, user_context

logger = logging.getLogger("mova.tenants")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class TenantContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.tenant = None
        request.tenant_membership = None
        request.organization = None
        request.organization_membership = None
        request.organization_context_error = ""
        request.available_tenant_memberships = []

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            self._resolve_tenant(request, user)

        return self.get_response(request)

    def _resolve_tenant(self, request, user) -> None:
        from platform_core.identity.models import TenantMembership
        from platform_core.tenants.models import Tenant

        requested_tenant = request.headers.get("X-Tenant-ID", "").strip()
        requested_tenant_id = None
        if requested_tenant:
            try:
                requested_tenant_id = uuid.UUID(requested_tenant)
            except ValueError:
                logger.info("ignoring malformed tenant selector")

        with user_context(user.pk):
            memberships = list(
                TenantMembership.objects.filter(user=user, is_active=True).order_by(
                    "created_at"
                )
            )

        available: list[tuple[TenantMembership, Tenant]] = []
        for membership in memberships:
            with tenant_context(membership.tenant_id):
                tenant = Tenant.objects.filter(
                    id=membership.tenant_id, status=Tenant.Status.ACTIVE
                ).first()
            if tenant is not None:
                membership.tenant = tenant
                available.append((membership, tenant))

        request.available_tenant_memberships = [item[0] for item in available]

        selected = None
        if requested_tenant_id is not None:
            selected = next(
                (item for item in available if item[1].id == requested_tenant_id), None
            )
        elif available:
            selected = available[0]

        if selected is None:
            logger.info("authenticated user has no active tenant membership")
            return

        membership, tenant = selected
        request.tenant = tenant
        request.tenant_membership = membership
        self._resolve_organization(request, user, membership, tenant)

    def _resolve_organization(self, request, user, membership, tenant) -> None:
        from platform_core.identity.models import OrganizationMembership
        from platform_core.organizations.models import Organization

        with tenant_context(tenant.id):
            organization_memberships = list(
                OrganizationMembership.objects.filter(
                    tenant=tenant,
                    user=user,
                    is_active=True,
                    organization__status=Organization.Status.ACTIVE,
                )
                .select_related("organization")
                .order_by("organization__name")
            )

        requested_organization = request.headers.get("X-Organization-ID", "").strip()
        if requested_organization:
            try:
                requested_organization_id = uuid.UUID(requested_organization)
            except ValueError:
                request.organization_context_error = "invalid_organization_selector"
                logger.info("rejecting malformed organization selector")
                return

            selected = next(
                (
                    item
                    for item in organization_memberships
                    if item.organization_id == requested_organization_id
                ),
                None,
            )
            if selected is None:
                request.organization_context_error = "organization_membership_required"
                logger.info("rejecting unauthorized organization selector")
                return
            request.organization = selected.organization
            request.organization_membership = selected
            return

        if request.method in SAFE_METHODS and len(organization_memberships) == 1:
            selected = organization_memberships[0]
            request.organization = selected.organization
            request.organization_membership = selected
