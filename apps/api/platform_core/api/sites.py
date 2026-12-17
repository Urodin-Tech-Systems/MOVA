from __future__ import annotations

from django.db import IntegrityError, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.permissions import (
    ACTION_SITE_CREATE,
    ACTION_SITE_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.events.service import enqueue_event
from platform_core.organizations.models import Site
from platform_core.tenants.context import tenant_context


class SiteSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=255)
    code = serializers.CharField(max_length=64)


def serialize_site(site: Site) -> dict:
    return {
        "id": str(site.id),
        "organization_id": str(site.organization_id),
        "name": site.name,
        "code": site.code,
        "status": site.status,
        "home_unit_id": str(site.home_unit_id) if site.home_unit_id else None,
    }


class SiteSchema(serializers.Serializer):
    id = serializers.UUIDField()
    organization_id = serializers.UUIDField()
    name = serializers.CharField()
    code = serializers.CharField()
    status = serializers.CharField()
    home_unit_id = serializers.UUIDField(allow_null=True)


class SiteListResponseSerializer(serializers.Serializer):
    results = SiteSchema(many=True)


class SiteListCreateView(APIView):
    """Tenant- and organization-scoped site endpoint."""

    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_SITE_CREATE if request.method == "POST" else ACTION_SITE_READ
        )
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["organization"],
        responses={200: SiteListResponseSerializer},
        description="List sites in the active tenant and organization.",
    )
    def get(self, request):
        with tenant_context(request.tenant.id, request.organization.id):
            sites = Site.objects.filter(
                tenant_id=request.tenant.id,
                organization_id=request.organization.id,
            ).order_by("name")
            results = [serialize_site(site) for site in sites]
        return Response({"results": results})

    @extend_schema(
        tags=["organization"],
        request=SiteSerializer,
        responses={201: SiteSchema},
        description="Create a site in the active organization.",
    )
    def post(self, request):
        serializer = SiteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        requested_organization = data.get("organization_id")

        if (
            requested_organization is not None
            and requested_organization != request.organization.id
        ):
            return Response(
                {
                    "error": {
                        "code": "invalid_organization",
                        "message": "Site must be created in the active organization.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        with tenant_context(request.tenant.id, request.organization.id):
            try:
                with transaction.atomic():
                    site = Site.objects.create(
                        tenant_id=request.tenant.id,
                        organization=request.organization,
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
            except IntegrityError:
                # Unique (tenant, organization, code): a duplicate code is a
                # client conflict, not a server error. The surrounding atomic
                # block has rolled back, so no partial audit/outbox remains.
                return Response(
                    {
                        "error": {
                            "code": "site_code_conflict",
                            "message": "A site with this code already exists in this organization.",
                        }
                    },
                    status=status.HTTP_409_CONFLICT,
                )

        return Response(serialize_site(site), status=status.HTTP_201_CREATED)
