from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.authorization.services import (
    granted_platform_permission_codes,
    granted_tenant_permission_codes,
)
from platform_core.identity.models import OrganizationMembership
from platform_core.organizations.models import Organization
from platform_core.tenants.context import tenant_context


class UserSchema(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()


class TenantSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()
    status = serializers.CharField()


class OrganizationSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    code = serializers.CharField()
    status = serializers.CharField()


class AvailableTenantSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()
    organizations = OrganizationSchema(many=True)
    permissions = serializers.ListField(child=serializers.CharField())


class ContextSchema(serializers.Serializer):
    user = UserSchema()
    active_tenant = TenantSchema(allow_null=True)
    active_organization = OrganizationSchema(allow_null=True)
    available_tenants = AvailableTenantSchema(many=True)
    permissions = serializers.ListField(child=serializers.CharField())
    platform_permissions = serializers.ListField(child=serializers.CharField())
    context_error = serializers.CharField()


class SessionSchema(serializers.Serializer):
    authenticated = serializers.BooleanField()
    csrf_token = serializers.CharField()
    user = UserSchema(required=False)
    active_tenant = TenantSchema(required=False, allow_null=True)
    active_organization = OrganizationSchema(required=False, allow_null=True)
    available_tenants = AvailableTenantSchema(many=True, required=False)
    permissions = serializers.ListField(child=serializers.CharField(), required=False)
    platform_permissions = serializers.ListField(
        child=serializers.CharField(), required=False
    )
    context_error = serializers.CharField(required=False)


def serialize_user(user) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
    }


def serialize_tenant(tenant) -> dict:
    if tenant is None:
        return None
    return {
        "id": str(tenant.id),
        "name": tenant.name,
        "slug": tenant.slug,
        "status": tenant.status,
    }


def serialize_organization(organization) -> dict:
    if organization is None:
        return None
    return {
        "id": str(organization.id),
        "name": organization.name,
        "code": organization.code,
        "status": organization.status,
    }


def build_context_payload(request) -> dict:
    user = request.user
    tenant = getattr(request, "tenant", None)
    organization = getattr(request, "organization", None)
    tenant_membership = getattr(request, "tenant_membership", None)
    organization_membership = getattr(request, "organization_membership", None)

    available_tenants = []
    for membership in getattr(request, "available_tenant_memberships", []):
        member_tenant = membership.tenant
        with tenant_context(member_tenant.id):
            organizations = list(
                OrganizationMembership.objects.filter(
                    tenant=member_tenant,
                    user=user,
                    is_active=True,
                    organization__status=Organization.Status.ACTIVE,
                )
                .select_related("organization")
                .order_by("organization__name")
            )
            member_org = organization if member_tenant.id == getattr(tenant, "id", None) else None
            member_org_membership = (
                organization_membership
                if member_tenant.id == getattr(tenant, "id", None)
                else None
            )
            permissions = granted_tenant_permission_codes(
                user=user,
                tenant=member_tenant,
                membership=membership,
                organization=member_org,
                organization_membership=member_org_membership,
            )
        available_tenants.append(
            {
                "id": str(member_tenant.id),
                "name": member_tenant.name,
                "slug": member_tenant.slug,
                "organizations": [
                    serialize_organization(item.organization) for item in organizations
                ],
                "permissions": sorted(permissions),
            }
        )

    permissions = set()
    if tenant is not None and tenant_membership is not None:
        with tenant_context(tenant.id, organization.id if organization else None):
            permissions = granted_tenant_permission_codes(
                user=user,
                tenant=tenant,
                membership=tenant_membership,
                organization=organization,
                organization_membership=organization_membership,
            )

    return {
        "user": serialize_user(user),
        "active_tenant": serialize_tenant(tenant),
        "active_organization": serialize_organization(organization),
        "available_tenants": available_tenants,
        "permissions": sorted(permissions),
        "platform_permissions": sorted(granted_platform_permission_codes(user)),
        "context_error": getattr(request, "organization_context_error", ""),
    }


class ContextView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["context"],
        responses={200: ContextSchema},
        description=(
            "Return the authenticated user's active tenant and organization "
            "context together with the permissions granted at that scope."
        ),
    )
    def get(self, request):
        return Response(build_context_payload(request))
