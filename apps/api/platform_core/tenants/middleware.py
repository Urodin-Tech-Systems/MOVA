"""Resolve tenant context from verified identity and membership.

A client-supplied tenant header is treated as a selector only. It is accepted
only when it matches an active membership for the authenticated user.
"""
from __future__ import annotations

import logging
import uuid

from platform_core.tenants.context import user_context

logger = logging.getLogger("mova.tenants")


class TenantContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.tenant = None
        request.tenant_membership = None
        request.organization = None

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            from platform_core.identity.models import TenantMembership

            requested_tenant = request.headers.get("X-Tenant-ID", "").strip()
            requested_tenant_id = None
            if requested_tenant:
                try:
                    requested_tenant_id = uuid.UUID(requested_tenant)
                except ValueError:
                    logger.info("ignoring malformed tenant selector")

            with user_context(user.pk):
                memberships = (
                    TenantMembership.objects.filter(
                        user=user, is_active=True, tenant__status="active"
                    )
                    .select_related("tenant")
                    .order_by("tenant__name")
                )
                if requested_tenant_id is not None:
                    membership = memberships.filter(
                        tenant_id=requested_tenant_id
                    ).first()
                else:
                    membership = memberships.first()
            if membership is not None:
                request.tenant = membership.tenant
                request.tenant_membership = membership
            else:
                logger.info("authenticated user has no active tenant membership")

        return self.get_response(request)
