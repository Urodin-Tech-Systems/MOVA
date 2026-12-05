from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.bootstrap import ensure_scope
from platform_core.authorization.models import AccessScope, Role, RoleAssignment
from platform_core.authorization.permissions import (
    ACTION_ASSIGNMENT_MANAGE,
    ACTION_ASSIGNMENT_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.authorization.services import grantable_permission_codes
from platform_core.identity.models import OrganizationMembership, TenantMembership
from platform_core.organizations.models import Organization
from platform_core.tenants.context import tenant_context


def serialize_assignment(assignment: RoleAssignment) -> dict:
    return {
        "id": str(assignment.id),
        "membership_id": str(assignment.membership_id),
        "user_id": str(assignment.membership.user_id),
        "user_email": assignment.membership.user.email,
        "role_id": str(assignment.role_id),
        "role_code": assignment.role.code,
        "scope": {
            "type": assignment.scope.scope_type,
            "organization_id": (
                str(assignment.scope.organization_id)
                if assignment.scope.organization_id
                else None
            ),
        },
        "status": assignment.status,
        "effective_from": (
            assignment.effective_from.isoformat() if assignment.effective_from else None
        ),
        "effective_to": (
            assignment.effective_to.isoformat() if assignment.effective_to else None
        ),
        "reason": assignment.reason,
        "source": assignment.source,
    }


class AssignmentScopeSchema(serializers.Serializer):
    type = serializers.CharField()
    organization_id = serializers.UUIDField(allow_null=True)


class AssignmentSchema(serializers.Serializer):
    id = serializers.UUIDField()
    membership_id = serializers.UUIDField()
    user_id = serializers.UUIDField()
    user_email = serializers.EmailField()
    role_id = serializers.UUIDField()
    role_code = serializers.CharField()
    scope = AssignmentScopeSchema()
    status = serializers.CharField()
    effective_from = serializers.DateTimeField(allow_null=True)
    effective_to = serializers.DateTimeField(allow_null=True)
    reason = serializers.CharField()
    source = serializers.CharField()


class AssignmentListResponseSerializer(serializers.Serializer):
    results = AssignmentSchema(many=True)


class AssignmentCreateSerializer(serializers.Serializer):
    membership_id = serializers.UUIDField()
    role_id = serializers.UUIDField()
    scope_type = serializers.ChoiceField(choices=AccessScope.ScopeType.choices)
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    effective_from = serializers.DateTimeField(required=False, allow_null=True)
    effective_to = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        scope_type = attrs["scope_type"]
        organization_id = attrs.get("organization_id")
        if scope_type == AccessScope.ScopeType.ORGANIZATION and not organization_id:
            raise serializers.ValidationError(
                {"organization_id": "Organization scope requires an organization."}
            )
        if scope_type == AccessScope.ScopeType.TENANT and organization_id:
            raise serializers.ValidationError(
                {"organization_id": "Tenant scope must not name an organization."}
            )
        effective_from = attrs.get("effective_from")
        effective_to = attrs.get("effective_to")
        if effective_from and effective_to and effective_to <= effective_from:
            raise serializers.ValidationError(
                {"effective_to": "Effective-to must be after effective-from."}
            )
        return attrs


class AssignmentListCreateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_ASSIGNMENT_MANAGE if request.method == "POST" else ACTION_ASSIGNMENT_READ
        )
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["authorization"],
        responses={200: AssignmentListResponseSerializer},
        description="List role assignments in the active tenant.",
    )
    def get(self, request):
        with tenant_context(
            request.tenant.id,
            request.organization.id if request.organization else None,
        ):
            assignments = (
                RoleAssignment.objects.filter(tenant=request.tenant)
                .select_related("membership__user", "role", "scope")
                .order_by("membership__user__email", "role__code")
            )
            results = [serialize_assignment(item) for item in assignments]
        return Response({"results": results})

    @extend_schema(
        tags=["authorization"],
        request=AssignmentCreateSerializer,
        responses={201: AssignmentSchema},
        description=(
            "Assign a role to a tenant membership. The actor cannot grant "
            "permissions they do not themselves hold."
        ),
    )
    def post(self, request):
        serializer = AssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with tenant_context(request.tenant.id):
            membership = (
                TenantMembership.objects.filter(
                    id=data["membership_id"],
                    tenant=request.tenant,
                    is_active=True,
                )
                .select_related("user")
                .first()
            )
            if membership is None:
                return Response(
                    {
                        "error": {
                            "code": "invalid_membership",
                            "message": "Membership is not active in the tenant.",
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            organization = None
            if data.get("organization_id"):
                organization = Organization.objects.filter(
                    id=data["organization_id"],
                    tenant=request.tenant,
                    status=Organization.Status.ACTIVE,
                ).first()
                if organization is None:
                    return Response(
                        {
                            "error": {
                                "code": "invalid_organization",
                                "message": "Organization is not active in the tenant.",
                            }
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        with tenant_context(
            request.tenant.id, organization.id if organization else None
        ):
            role = Role.objects.filter(
                id=data["role_id"],
                tenant=request.tenant,
                status=Role.Status.ACTIVE,
            ).first()
            if role is None:
                return Response(
                    {
                        "error": {
                            "code": "invalid_role",
                            "message": "Role is not active in the tenant.",
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if role.organization_id and (
                organization is None or role.organization_id != organization.id
            ):
                return Response(
                    {
                        "error": {
                            "code": "role_scope_mismatch",
                            "message": "Organization role must be assigned in its organization.",
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if organization is not None:
                member_org = OrganizationMembership.objects.filter(
                    tenant=request.tenant,
                    organization=organization,
                    user=membership.user,
                    is_active=True,
                ).first()
                if member_org is None:
                    return Response(
                        {
                            "error": {
                                "code": "organization_membership_required",
                                "message": "Target user is not an active organization member.",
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
            role_permissions = {
                item.permission.code for item in role.role_permissions.all()
            }
            if not role_permissions.issubset(actor_permissions):
                return Response(
                    {
                        "error": {
                            "code": "privilege_escalation_blocked",
                            "message": "You cannot grant permissions you do not hold.",
                        }
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            scope = ensure_scope(
                request.tenant,
                data["scope_type"],
                organization,
                label=(
                    f"{data['scope_type']}:"
                    f"{organization.code if organization else request.tenant.slug}"
                ),
            )
            existing = RoleAssignment.objects.filter(
                tenant=request.tenant,
                membership=membership,
                role=role,
                scope=scope,
                status=RoleAssignment.Status.ACTIVE,
            ).first()
            if existing is not None:
                return Response(
                    {
                        "error": {
                            "code": "assignment_exists",
                            "message": "This role assignment already exists.",
                        }
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            with transaction.atomic():
                assignment = RoleAssignment.objects.create(
                    tenant=request.tenant,
                    membership=membership,
                    role=role,
                    scope=scope,
                    effective_from=data.get("effective_from"),
                    effective_to=data.get("effective_to"),
                    reason=data.get("reason", ""),
                    assigned_by=request.user,
                    source="api",
                )
                assignment = (
                    RoleAssignment.objects.filter(id=assignment.id)
                    .select_related("membership__user", "role", "scope")
                    .get()
                )
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.assignment.create",
                    target_type="role_assignment",
                    target_id=assignment.id,
                    after=serialize_assignment(assignment),
                    correlation_id=getattr(request, "correlation_id", ""),
                )

        return Response(serialize_assignment(assignment), status=status.HTTP_201_CREATED)


class AssignmentRevokeView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_ASSIGNMENT_MANAGE

    @extend_schema(
        tags=["authorization"],
        request=None,
        responses={200: AssignmentSchema},
        description="Revoke an active role assignment.",
    )
    def post(self, request, assignment_id):
        with tenant_context(
            request.tenant.id,
            request.organization.id if request.organization else None,
        ):
            assignment = (
                RoleAssignment.objects.filter(
                    id=assignment_id, tenant=request.tenant
                )
                .select_related("membership__user", "role", "scope")
                .first()
            )
            if assignment is None:
                return Response(
                    {
                        "error": {
                            "code": "not_found",
                            "message": "Role assignment was not found in the active tenant.",
                        }
                    },
                    status=status.HTTP_404_NOT_FOUND,
                )

            before = serialize_assignment(assignment)
            with transaction.atomic():
                assignment.status = RoleAssignment.Status.REVOKED
                assignment.effective_to = assignment.effective_to or timezone.now()
                assignment.save(
                    update_fields=["status", "effective_to", "updated_at"]
                )
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.assignment.revoke",
                    target_type="role_assignment",
                    target_id=assignment.id,
                    before=before,
                    after=serialize_assignment(assignment),
                    correlation_id=getattr(request, "correlation_id", ""),
                )

        return Response(serialize_assignment(assignment))
