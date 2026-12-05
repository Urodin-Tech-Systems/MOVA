from __future__ import annotations

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.models import Permission, Role, RolePermission
from platform_core.authorization.permissions import (
    ACTION_ROLE_MANAGE,
    ACTION_ROLE_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.authorization.registry import PERMISSIONS
from platform_core.authorization.services import grantable_permission_codes
from platform_core.organizations.models import Organization
from platform_core.tenants.context import tenant_context


def serialize_role(role: Role) -> dict:
    return {
        "id": str(role.id),
        "code": role.code,
        "name": role.name,
        "description": role.description,
        "status": role.status,
        "is_system": role.is_system,
        "organization_id": str(role.organization_id) if role.organization_id else None,
        "permission_codes": sorted(
            item.permission.code for item in role.role_permissions.all()
        ),
    }


class RoleSchema(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    status = serializers.CharField()
    is_system = serializers.BooleanField()
    organization_id = serializers.UUIDField(allow_null=True)
    permission_codes = serializers.ListField(child=serializers.CharField())


class RoleListResponseSerializer(serializers.Serializer):
    results = RoleSchema(many=True)


class RoleCreateSerializer(serializers.Serializer):
    code = serializers.RegexField(r"^[a-z][a-z0-9_.-]{1,63}$")
    name = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    permission_codes = serializers.ListField(
        child=serializers.CharField(max_length=128), required=False, default=list
    )

    def validate_permission_codes(self, value):
        unknown = sorted(set(value) - set(PERMISSIONS))
        if unknown:
            raise serializers.ValidationError(
                f"Unknown permission codes: {', '.join(unknown)}"
            )
        platform_codes = sorted(
            code for code in value if PERMISSIONS[code].is_platform
        )
        if platform_codes:
            raise serializers.ValidationError(
                f"Platform permissions cannot be assigned to tenant roles: "
                f"{', '.join(platform_codes)}"
            )
        if self.initial_data.get("organization_id"):
            tenant_wide = sorted(
                code
                for code in value
                if not PERMISSIONS[code].requires_organization
            )
            if tenant_wide:
                raise serializers.ValidationError(
                    "Organization roles can only contain organization-scoped "
                    f"permissions: {', '.join(tenant_wide)}"
                )
        return value


class RoleListCreateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_ROLE_MANAGE if request.method == "POST" else ACTION_ROLE_READ
        )
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["authorization"],
        responses={200: RoleListResponseSerializer},
        description="List tenant and organization roles visible in the active tenant.",
    )
    def get(self, request):
        with tenant_context(
            request.tenant.id,
            request.organization.id if request.organization else None,
        ):
            roles = (
                Role.objects.filter(tenant=request.tenant)
                .prefetch_related("role_permissions__permission")
                .order_by("code")
            )
            results = [serialize_role(role) for role in roles]
        return Response({"results": results})

    @extend_schema(
        tags=["authorization"],
        request=RoleCreateSerializer,
        responses={201: RoleSchema},
        description="Create a tenant-wide or organization-scoped role.",
    )
    def post(self, request):
        serializer = RoleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with tenant_context(request.tenant.id):
            organization = None
            if data.get("organization_id"):
                organization = Organization.objects.filter(
                    id=data["organization_id"], tenant=request.tenant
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

        with tenant_context(
            request.tenant.id, organization.id if organization else None
        ):
            if Role.objects.filter(
                tenant=request.tenant, organization=organization, code=data["code"]
            ).exists():
                return Response(
                    {
                        "error": {
                            "code": "role_exists",
                            "message": "A role with this code already exists in this scope.",
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            unique_codes = sorted(set(data["permission_codes"]))
            permissions = list(Permission.objects.filter(code__in=unique_codes))
            if len(permissions) != len(unique_codes):
                return Response(
                    {
                        "error": {
                            "code": "unknown_permission",
                            "message": "One or more permission codes do not exist.",
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            actor_permissions = grantable_permission_codes(
                user=request.user,
                tenant=request.tenant,
                membership=request.tenant_membership,
                organization=organization,
            )
            if not set(unique_codes).issubset(actor_permissions):
                return Response(
                    {
                        "error": {
                            "code": "privilege_escalation_blocked",
                            "message": "You cannot grant permissions you do not hold.",
                        }
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            with transaction.atomic():
                role = Role.objects.create(
                    tenant=request.tenant,
                    organization=organization,
                    code=data["code"],
                    name=data["name"],
                    description=data.get("description", ""),
                )
                RolePermission.objects.bulk_create(
                    [
                        RolePermission(
                            tenant=request.tenant, role=role, permission=permission
                        )
                        for permission in permissions
                    ]
                )
                role = (
                    Role.objects.filter(id=role.id)
                    .prefetch_related("role_permissions__permission")
                    .get()
                )
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.role.create",
                    target_type="role",
                    target_id=role.id,
                    after=serialize_role(role),
                    correlation_id=getattr(request, "correlation_id", ""),
                )

        return Response(serialize_role(role), status=status.HTTP_201_CREATED)


class RolePermissionUpdateSerializer(serializers.Serializer):
    permission_codes = serializers.ListField(
        child=serializers.CharField(max_length=128), allow_empty=True
    )

    def validate_permission_codes(self, value):
        unknown = sorted(set(value) - set(PERMISSIONS))
        if unknown:
            raise serializers.ValidationError(
                f"Unknown permission codes: {', '.join(unknown)}"
            )
        platform_codes = sorted(code for code in value if PERMISSIONS[code].is_platform)
        if platform_codes:
            raise serializers.ValidationError(
                f"Platform permissions cannot be assigned to tenant roles: "
                f"{', '.join(platform_codes)}"
            )
        return value


class RolePermissionUpdateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = ACTION_ROLE_MANAGE
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["authorization"],
        request=RolePermissionUpdateSerializer,
        responses={200: RoleSchema},
        description="Replace the permission set of an existing role.",
    )
    def post(self, request, role_id):
        serializer = RolePermissionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        codes = serializer.validated_data["permission_codes"]

        with tenant_context(
            request.tenant.id,
            request.organization.id if request.organization else None,
        ):
            role = (
                Role.objects.filter(id=role_id, tenant=request.tenant)
                .prefetch_related("role_permissions__permission")
                .first()
            )
            if role is None:
                return Response(
                    {
                        "error": {
                            "code": "not_found",
                            "message": "Role was not found in the active tenant.",
                        }
                    },
                    status=status.HTTP_404_NOT_FOUND,
                )

            if role.organization_id:
                tenant_wide = sorted(
                    code
                    for code in codes
                    if not PERMISSIONS[code].requires_organization
                )
                if tenant_wide:
                    return Response(
                        {
                            "error": {
                                "code": "invalid_role_permissions",
                                "message": (
                                    "Organization roles can only contain "
                                    "organization-scoped permissions."
                                ),
                                "details": {"permission_codes": tenant_wide},
                            }
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            unique_codes = sorted(set(codes))
            permissions = list(Permission.objects.filter(code__in=unique_codes))
            if len(permissions) != len(unique_codes):
                return Response(
                    {
                        "error": {
                            "code": "unknown_permission",
                            "message": "One or more permission codes do not exist.",
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            actor_permissions = grantable_permission_codes(
                user=request.user,
                tenant=request.tenant,
                membership=request.tenant_membership,
                organization=role.organization,
            )
            if not set(unique_codes).issubset(actor_permissions):
                return Response(
                    {
                        "error": {
                            "code": "privilege_escalation_blocked",
                            "message": "You cannot grant permissions you do not hold.",
                        }
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            before = serialize_role(role)
            with transaction.atomic():
                RolePermission.objects.filter(tenant=request.tenant, role=role).delete()
                RolePermission.objects.bulk_create(
                    [
                        RolePermission(
                            tenant=request.tenant, role=role, permission=permission
                        )
                        for permission in permissions
                    ]
                )
                role = (
                    Role.objects.filter(id=role.id)
                    .prefetch_related("role_permissions__permission")
                    .get()
                )
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.role.permissions.update",
                    target_type="role",
                    target_id=role.id,
                    before=before,
                    after=serialize_role(role),
                    correlation_id=getattr(request, "correlation_id", ""),
                )

        return Response(serialize_role(role))
