"""Role administration (D2): Tier-1 renames/archive, diff-based bundles.

Sensitive additions route to Tier-2 maker-checker (ADR-034) and return
202 with the governance proposal; pure removals/narrowing apply
immediately. System roles are bootstrap-managed and immutable here.
"""

from __future__ import annotations

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.governance import (
    GovernanceChange,
    propose_change,
    sensitive_codes,
    serialize_change,
)
from platform_core.authorization.models import Permission, Role, RolePermission
from platform_core.authorization.permissions import (
    ACTION_ROLE_MANAGE,
    ACTION_ROLE_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.authorization.registry import PERMISSIONS, classify_inheritance
from platform_core.authorization.services import grantable_permission_codes
from platform_core.events.service import enqueue_event
from platform_core.organizations.models import Organization
from platform_core.tenants.context import tenant_context


def serialize_role(role: Role) -> dict:
    perms = []
    for item in role.role_permissions.all():
        definition = PERMISSIONS.get(item.permission.code)
        perms.append(
            {
                "code": item.permission.code,
                "is_sensitive": bool(definition and definition.is_sensitive),
                "inheritance": classify_inheritance(definition) if definition else "none",
            }
        )
    return {
        "id": str(role.id),
        "code": role.code,
        "name": role.name,
        "description": role.description,
        "status": role.status,
        "is_system": role.is_system,
        "version": role.version,
        "organization_id": str(role.organization_id) if role.organization_id else None,
        "permission_codes": sorted(p["code"] for p in perms),
        "permissions": sorted(perms, key=lambda p: p["code"]),
    }


class RoleSchema(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    status = serializers.CharField()
    is_system = serializers.BooleanField()
    version = serializers.IntegerField(required=False)
    organization_id = serializers.UUIDField(allow_null=True)
    permission_codes = serializers.ListField(child=serializers.CharField())
    permissions = serializers.ListField(child=serializers.DictField(), required=False)


class RoleListResponseSerializer(serializers.Serializer):
    results = RoleSchema(many=True)


def _err(code, message, http_status=status.HTTP_400_BAD_REQUEST):
    return Response({"error": {"code": code, "message": message}}, status=http_status)


class RoleCreateSerializer(serializers.Serializer):
    code = serializers.RegexField(r"^[a-z][a-z0-9_.-]{1,63}$")
    name = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    permission_codes = serializers.ListField(
        child=serializers.CharField(max_length=128), required=False, default=list
    )
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    effective_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate_permission_codes(self, value):
        unknown = sorted(set(value) - set(PERMISSIONS))
        if unknown:
            raise serializers.ValidationError(f"Unknown permission codes: {', '.join(unknown)}")
        platform_codes = sorted(code for code in value if PERMISSIONS[code].is_platform)
        if platform_codes:
            raise serializers.ValidationError(
                "Platform permissions cannot be assigned to tenant roles: "
                f"{', '.join(platform_codes)}"
            )
        if self.initial_data.get("organization_id"):
            tenant_wide = sorted(
                code for code in value if not PERMISSIONS[code].requires_organization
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
        self.required_action = ACTION_ROLE_MANAGE if request.method == "POST" else ACTION_ROLE_READ
        # D3.1: role creation is a management action -- direct grants only.
        self.direct_authorization_only = request.method != "GET"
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
        responses={201: RoleSchema, 202: RoleSchema},
        description="Create a role; sensitive bundles need Tier-2 approval (202).",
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
                    return _err(
                        "invalid_organization", "Organization does not belong to the active tenant."
                    )
        with tenant_context(request.tenant.id, organization.id if organization else None):
            if Role.objects.filter(
                tenant=request.tenant, organization=organization, code=data["code"]
            ).exists():
                return _err("role_exists", "A role with this code already exists in this scope.")
            unique_codes = sorted(set(data["permission_codes"]))
            permissions = list(Permission.objects.filter(code__in=unique_codes))
            if len(permissions) != len(unique_codes):
                return _err("unknown_permission", "One or more permission codes do not exist.")
            actor_permissions = grantable_permission_codes(
                user=request.user,
                tenant=request.tenant,
                membership=request.tenant_membership,
                organization=organization,
            )
            if not set(unique_codes).issubset(actor_permissions):
                return _err(
                    "privilege_escalation_blocked",
                    "You cannot grant permissions you do not hold.",
                    status.HTTP_403_FORBIDDEN,
                )
            sensitive = sensitive_codes(unique_codes)
            if sensitive:
                reason = (data.get("reason") or "").strip()
                if not reason:
                    return _err(
                        "reason_required",
                        "A reason is required to propose a role with sensitive permissions.",
                    )
                with transaction.atomic():
                    change = propose_change(
                        tenant=request.tenant,
                        organization=organization,
                        change_type=GovernanceChange.ChangeType.ROLE_CREATE,
                        target_type="role",
                        target_id="",
                        before=None,
                        after={
                            "code": data["code"],
                            "name": data["name"],
                            "description": data.get("description", ""),
                            "organization_id": str(organization.id) if organization else None,
                            "permission_codes": unique_codes,
                        },
                        reason=reason,
                        maker=request.user,
                        effective_at=data.get("effective_at"),
                    )
                    record_audit_event(
                        tenant=request.tenant,
                        actor=request.user,
                        action="authorization.governance.propose",
                        target_type="governance_change",
                        target_id=change.id,
                        after=serialize_change(change),
                        correlation_id=getattr(request, "correlation_id", ""),
                        source="governance",
                    )
                    enqueue_event(
                        tenant=request.tenant,
                        event_type="authorization.governance.proposed",
                        aggregate_type="governance_change",
                        aggregate_id=change.id,
                        payload=serialize_change(change),
                        correlation_id=getattr(request, "correlation_id", ""),
                    )
                payload = serialize_change(change)
                payload["governance_change_id"] = str(change.id)
                return Response(payload, status=status.HTTP_202_ACCEPTED)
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
                        RolePermission(tenant=request.tenant, role=role, permission=p)
                        for p in permissions
                    ]
                )
                role = (
                    Role.objects.filter(id=role.id)
                    .prefetch_related("role_permissions__permission")
                    .get()
                )
                serialized = serialize_role(role)
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.role.create",
                    target_type="role",
                    target_id=role.id,
                    after=serialized,
                    correlation_id=getattr(request, "correlation_id", ""),
                )
                enqueue_event(
                    tenant=request.tenant,
                    event_type="authorization.role.created",
                    aggregate_type="role",
                    aggregate_id=role.id,
                    payload=serialized,
                    correlation_id=getattr(request, "correlation_id", ""),
                )
        return Response(serialized, status=status.HTTP_201_CREATED)


class RolePatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    expected_version = serializers.IntegerField()


class RoleDetailView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_ROLE_MANAGE
    direct_authorization_only = True

    @extend_schema(
        tags=["authorization"],
        request=RolePatchSerializer,
        responses={200: RoleSchema},
        description="Rename a non-system role (Tier-1, audited, versioned).",
    )
    def patch(self, request, role_id):
        serializer = RolePatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            with transaction.atomic():
                role = (
                    Role.objects.select_for_update()
                    .filter(id=role_id, tenant=request.tenant)
                    .first()
                )
                if role is None:
                    return _err(
                        "not_found",
                        "Role was not found in the active tenant.",
                        status.HTTP_404_NOT_FOUND,
                    )
                if role.is_system:
                    return _err(
                        "system_role_immutable",
                        "System roles are bootstrap-managed and cannot be modified.",
                        status.HTTP_403_FORBIDDEN,
                    )
                if data["expected_version"] != role.version:
                    return _err(
                        "version_conflict",
                        "Role was modified concurrently.",
                        status.HTTP_409_CONFLICT,
                    )
                new_name = data.get("name", role.name)
                new_desc = data.get("description", role.description)
                if new_name == role.name and new_desc == role.description:
                    role = (
                        Role.objects.filter(id=role.id)
                        .prefetch_related("role_permissions__permission")
                        .get()
                    )
                    return Response(serialize_role(role))
                before = serialize_role(role)
                with transaction.atomic():
                    role.name = new_name
                    role.description = new_desc
                    role.version += 1
                    role.save(update_fields=["name", "description", "version", "updated_at"])
                    role = (
                        Role.objects.filter(id=role.id)
                        .prefetch_related("role_permissions__permission")
                        .get()
                    )
                    serialized = serialize_role(role)
                    record_audit_event(
                        tenant=request.tenant,
                        actor=request.user,
                        action="authorization.role.update",
                        target_type="role",
                        target_id=role.id,
                        before=before,
                        after=serialized,
                        correlation_id=getattr(request, "correlation_id", ""),
                    )
                    enqueue_event(
                        tenant=request.tenant,
                        event_type="authorization.role.updated",
                        aggregate_type="role",
                        aggregate_id=role.id,
                        payload=serialized,
                        correlation_id=getattr(request, "correlation_id", ""),
                    )
        return Response(serialized)

class RoleArchiveSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(required=False, allow_null=True)


class RoleArchiveView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_ROLE_MANAGE
    direct_authorization_only = True

    @extend_schema(
        tags=["authorization"], request=RoleArchiveSerializer, responses={200: RoleSchema}
    )
    def post(self, request, role_id):
        serializer = RoleArchiveSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        expected = serializer.validated_data.get("expected_version")
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            with transaction.atomic():
                role = (
                    Role.objects.select_for_update()
                    .filter(id=role_id, tenant=request.tenant)
                    .first()
                )
                if role is None:
                    return _err(
                        "not_found",
                        "Role was not found in the active tenant.",
                        status.HTTP_404_NOT_FOUND,
                    )
                if role.is_system:
                    return _err(
                        "system_role_immutable",
                        "System roles cannot be archived.",
                        status.HTTP_403_FORBIDDEN,
                    )
                if expected is not None and expected != role.version:
                    return _err(
                        "version_conflict",
                        "Role was modified concurrently.",
                        status.HTTP_409_CONFLICT,
                    )
                if role.status == Role.Status.ARCHIVED:
                    role = (
                        Role.objects.filter(id=role.id)
                        .prefetch_related("role_permissions__permission")
                        .get()
                    )
                    return Response(serialize_role(role))
                before = serialize_role(role)
                with transaction.atomic():
                    role.status = Role.Status.ARCHIVED
                    role.version += 1
                    role.save(update_fields=["status", "version", "updated_at"])
                    role = (
                        Role.objects.filter(id=role.id)
                        .prefetch_related("role_permissions__permission")
                        .get()
                    )
                    serialized = serialize_role(role)
                    record_audit_event(
                        tenant=request.tenant,
                        actor=request.user,
                        action="authorization.role.archive",
                        target_type="role",
                        target_id=role.id,
                        before=before,
                        after=serialized,
                        correlation_id=getattr(request, "correlation_id", ""),
                    )
                    enqueue_event(
                        tenant=request.tenant,
                        event_type="authorization.role.archived",
                        aggregate_type="role",
                        aggregate_id=role.id,
                        payload=serialized,
                        correlation_id=getattr(request, "correlation_id", ""),
                    )
        return Response(serialized)


class RolePermissionUpdateSerializer(serializers.Serializer):
    permission_codes = serializers.ListField(
        child=serializers.CharField(max_length=128), allow_empty=True
    )
    expected_version = serializers.IntegerField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    effective_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate_permission_codes(self, value):
        unknown = sorted(set(value) - set(PERMISSIONS))
        if unknown:
            raise serializers.ValidationError(f"Unknown permission codes: {', '.join(unknown)}")
        platform_codes = sorted(code for code in value if PERMISSIONS[code].is_platform)
        if platform_codes:
            raise serializers.ValidationError(
                "Platform permissions cannot be assigned to tenant roles: "
                f"{', '.join(platform_codes)}"
            )
        return value


class RolePermissionUpdateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_ROLE_MANAGE
    direct_authorization_only = True

    @extend_schema(
        tags=["authorization"],
        request=RolePermissionUpdateSerializer,
        responses={200: RoleSchema, 202: RoleSchema},
        description="Replace bundle; sensitive adds need Tier-2 (202).",
    )
    def post(self, request, role_id):
        serializer = RolePermissionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        codes = serializer.validated_data["permission_codes"]
        expected_version = serializer.validated_data.get("expected_version")
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            role = (
                Role.objects.filter(id=role_id, tenant=request.tenant)
                .prefetch_related("role_permissions__permission")
                .first()
            )
            if role is None:
                return _err(
                    "not_found",
                    "Role was not found in the active tenant.",
                    status.HTTP_404_NOT_FOUND,
                )
            if role.is_system:
                return _err(
                    "system_role_immutable",
                    "System roles are bootstrap-managed.",
                    status.HTTP_403_FORBIDDEN,
                )
            if expected_version is not None and expected_version != role.version:
                return _err(
                    "version_conflict", "Role was modified concurrently.", status.HTTP_409_CONFLICT
                )
            if role.organization_id:
                tenant_wide = sorted(
                    code for code in codes if not PERMISSIONS[code].requires_organization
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
                return _err("unknown_permission", "One or more permission codes do not exist.")
            actor_permissions = grantable_permission_codes(
                user=request.user,
                tenant=request.tenant,
                membership=request.tenant_membership,
                organization=role.organization,
            )
            if not set(unique_codes).issubset(actor_permissions):
                return _err(
                    "privilege_escalation_blocked",
                    "You cannot grant permissions you do not hold.",
                    status.HTTP_403_FORBIDDEN,
                )
            before = serialize_role(role)
            current_codes = set(before["permission_codes"])
            wanted = set(unique_codes)
            if current_codes == wanted:
                return Response(before)
            added_sensitive = sensitive_codes(wanted - current_codes)
            if added_sensitive:
                reason = (serializer.validated_data.get("reason") or "").strip()
                if not reason:
                    return _err(
                        "reason_required",
                        "A reason is required to propose adding sensitive permissions.",
                    )
                with transaction.atomic():
                    change = propose_change(
                        tenant=request.tenant,
                        organization=role.organization,
                        change_type=GovernanceChange.ChangeType.ROLE_PERMISSIONS,
                        target_type="role",
                        target_id=role.id,
                        before={
                            "role_id": str(role.id),
                            "permission_codes": sorted(current_codes),
                            "version": role.version,
                        },
                        after={"role_id": str(role.id), "permission_codes": unique_codes},
                        reason=reason,
                        maker=request.user,
                        effective_at=serializer.validated_data.get("effective_at"),
                        expected_version=role.version,
                    )
                    record_audit_event(
                        tenant=request.tenant,
                        actor=request.user,
                        action="authorization.governance.propose",
                        target_type="governance_change",
                        target_id=change.id,
                        after=serialize_change(change),
                        correlation_id=getattr(request, "correlation_id", ""),
                        source="governance",
                    )
                    enqueue_event(
                        tenant=request.tenant,
                        event_type="authorization.governance.proposed",
                        aggregate_type="governance_change",
                        aggregate_id=change.id,
                        payload=serialize_change(change),
                        correlation_id=getattr(request, "correlation_id", ""),
                    )
                payload = serialize_change(change)
                payload["governance_change_id"] = str(change.id)
                return Response(payload, status=status.HTTP_202_ACCEPTED)
            with transaction.atomic():
                RolePermission.objects.filter(
                    tenant=request.tenant, role=role, permission__code__in=current_codes - wanted
                ).delete()
                existing_codes = {
                    rp.permission.code for rp in RolePermission.objects.filter(role=role)
                }
                RolePermission.objects.bulk_create(
                    [
                        RolePermission(tenant=request.tenant, role=role, permission=p)
                        for p in permissions
                        if p.code not in existing_codes
                    ]
                )
                role.version += 1
                role.save(update_fields=["version", "updated_at"])
                role = (
                    Role.objects.filter(id=role.id)
                    .prefetch_related("role_permissions__permission")
                    .get()
                )
                serialized = serialize_role(role)
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.role.permissions.update",
                    target_type="role",
                    target_id=role.id,
                    before=before,
                    after=serialized,
                    correlation_id=getattr(request, "correlation_id", ""),
                )
                enqueue_event(
                    tenant=request.tenant,
                    event_type="authorization.role.permissions_changed",
                    aggregate_type="role",
                    aggregate_id=role.id,
                    payload=serialized,
                    correlation_id=getattr(request, "correlation_id", ""),
                )
        return Response(serialized)
