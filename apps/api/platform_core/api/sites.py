from __future__ import annotations

from django.db import transaction
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.permissions import HasTenantContext
from platform_core.events.service import enqueue_event
from platform_core.organizations.models import Organization, Site
from platform_core.tenants.context import tenant_context


class SiteSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    name = serializers.CharField(max_length=255)
    code = serializers.CharField(max_length=64)


def serialize_site(site: Site) -> dict:
    return {
        "id": str(site.id),
        "organization_id": str(site.organization_id),
        "name": site.name,
        "code": site.code,
        "status": site.status,
    }


class SiteListCreateView(APIView):
    """Foundation probe endpoint proving tenant-scoped reads and writes.

    Application filtering and PostgreSQL RLS both constrain access to the
    authenticated user's tenant.
    """

    permission_classes = [IsAuthenticated, HasTenantContext]

    def get(self, request):
        with tenant_context(request.tenant.id):
            sites = Site.objects.filter(tenant_id=request.tenant.id).order_by("name")
            results = [serialize_site(site) for site in sites]
        return Response({"results": results})

    def post(self, request):
        serializer = SiteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with tenant_context(request.tenant.id):
            organization = Organization.objects.filter(
                id=data["organization_id"], tenant_id=request.tenant.id
            ).first()
            if organization is None:
                return Response(
                    {
                        "error": {
                            "code": "invalid_organization",
                            "message": "Organization does not belong to the active tenant.",
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            with transaction.atomic():
                site = Site.objects.create(
                    tenant_id=request.tenant.id,
                    organization=organization,
                    name=data["name"],
                    code=data["code"],
                )
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="organization.site.create",
                    target_type="site",
                    target_id=site.id,
                    after=serialize_site(site),
                    correlation_id=getattr(request, "correlation_id", ""),
                )
                enqueue_event(
                    tenant=request.tenant,
                    event_type="organization.site.created",
                    aggregate_type="site",
                    aggregate_id=site.id,
                    payload=serialize_site(site),
                    correlation_id=getattr(request, "correlation_id", ""),
                )

        return Response(serialize_site(site), status=status.HTTP_201_CREATED)
