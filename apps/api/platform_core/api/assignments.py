"""Role assignments (D2): unit scopes, Tier-2 sensitive unit grants.

Tenant/organization assignment creation keeps its pre-D2 immediate
semantics. A *unit-scoped* assignment whose role contains sensitive
permissions newly exposes sensitive reach and requires Tier-2
maker-checker (202). Suspension and revocation are always Tier-1
immediate and bypass any pending governance.
"""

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
from platform_core.authorization.governance import (
    GovernanceChange,
    propose_change,
    sensitive_codes,
    serialize_change,
)
from platform_core.authorization.models import AccessScope, Role, RoleAssignment
from platform_core.authorization.permissions import (
    ACTION_ASSIGNMENT_MANAGE,
    ACTION_ASSIGNMENT_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.authorization.services import grantable_permission_codes
from platform_core.events.service import enqueue_event
from platform_core.identity.models import OrganizationMembership, TenantMembership
from platform_core.organizations.models import Organization, OrganizationalUnit
from platform_core.tenants.context import tenant_context


def serialize_assignment(assignment: RoleAssignment) -> dict:
    scope = assignment.scope
    return {
        "id": str(assignment.id),
        "membership_id": str(assignment.membership_id),
        "user_id": str(assignment.membership.user_id),
        "user_email": assignment.membership.user.email,
        "role_id": str(assignment.role_id),
        "role_code": assignment.role.code,
        "version": assignment.version,
        "scope": {
            "type": scope.scope_type,
            "organization_id": str(scope.organization_id) if scope.organization_id else None,
            "unit_id": str(scope.unit_id) if scope.unit_id else None,
            "unit_code": scope.unit.code if scope.unit_id and scope.unit else None,
        },
        "status": assignment.status,
        "effective_from": assignment.effective_from.isoformat()
        if assignment.effective_from
        else None,
        "effective_to": assignment.effective_to.isoformat() if assignment.effective_to else None,
        "reason": assignment.reason,
        "source": assignment.source,
    }


class AssignmentScopeSchema(serializers.Serializer):
    type = serializers.CharField()
    organization_id = serializers.UUIDField(allow_null=True)
    unit_id = serializers.UUIDField(allow_null=True, required=False)
    unit_code = serializers.CharField(allow_null=True, required=False)


class AssignmentSchema(serializers.Serializer):
    id = serializers.UUIDField()
    membership_id = serializers.UUIDField()
    user_id = serializers.UUIDField()
    user_email = serializers.EmailField()
    role_id = serializers.UUIDField()
    role_code = serializers.CharField()
    version = serializers.IntegerField(required=False)
    scope = AssignmentScopeSchema()
    status = serializers.CharField()
    effective_from = serializers.DateTimeField(allow_null=True)
    effective_to = serializers.DateTimeField(allow_null=True)
    reason = serializers.CharField()
    source = serializers.CharField()


class AssignmentListResponseSerializer(serializers.Serializer):
    results = AssignmentSchema(many=True)


def _err(code, message, http_status=status.HTTP_400_BAD_REQUEST):
    return Response({"error": {"code": code, "message": message}}, status=http_status)


class AssignmentCreateSerializer(serializers.Serializer):
    membership_id = serializers.UUIDField()
    role_id = serializers.UUIDField()
    scope_type = serializers.ChoiceField(choices=AccessScope.ScopeType.choices)
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    unit_id = serializers.UUIDField(required=False, allow_null=True)
    effective_from = serializers.DateTimeField(required=False, allow_null=True)
    effective_to = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    effective_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        scope_type = attrs["scope_type"]
        organization_id = attrs.get("organization_id")
        unit_id = attrs.get("unit_id")
        if scope_type == AccessScope.ScopeType.ORGANIZATION and not organization_id:
            raise serializers.ValidationError(
                {"organization_id": "Organization scope requires an organization."}
            )
        if scope_type == AccessScope.ScopeType.TENANT and organization_id:
            raise serializers.ValidationError(
                {"organization_id": "Tenant scope must not name an organization."}
            )
        if scope_type == AccessScope.ScopeType.TENANT and unit_id:
            raise serializers.ValidationError({"unit_id": "Tenant scope must not name a unit."})
        if scope_type == AccessScope.ScopeType.SELF and unit_id:
            raise serializers.ValidationError({"unit_id": "Self scope must not name a unit."})
        if scope_type == AccessScope.ScopeType.UNIT and not unit_id:
            raise serializers.ValidationError({"unit_id": "Unit scope requires a unit."})
        if scope_type != AccessScope.ScopeType.UNIT and unit_id:
            raise serializers.ValidationError({"unit_id": "Only unit scope may name a unit."})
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
        # D3.1: assignment creation is a management action -- direct only.
        self.direct_authorization_only = request.method != "GET"
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["authorization"],
        responses={200: AssignmentListResponseSerializer},
        description="List role assignments in the active tenant.",
    )
    def get(self, request):
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            assignments = (
                RoleAssignment.objects.filter(tenant=request.tenant)
                .select_related("membership__user", "role", "scope", "scope__unit")
                .order_by("membership__user__email", "role__code")
            )
            results = [serialize_assignment(item) for item in assignments]
        return Response({"results": results})

    @extend_schema(
        tags=["authorization"],
        request=AssignmentCreateSerializer,
        responses={201: AssignmentSchema, 202: AssignmentSchema},
        description="Assign a role. Sensitive unit grants: Tier-2 (202).",
    )
    def post(self, request):
        serializer = AssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with tenant_context(request.tenant.id):
            membership = (
                TenantMembership.objects.filter(
                    id=data["membership_id"], tenant=request.tenant, is_active=True
                )
                .select_related("user")
                .first()
            )
            if membership is None:
                return _err("invalid_membership", "Membership is not active in the tenant.")
            organization = None
            if data.get("organization_id"):
                organization = Organization.objects.filter(
                    id=data["organization_id"],
                    tenant=request.tenant,
                    status=Organization.Status.ACTIVE,
                ).first()
                if organization is None:
                    return _err("invalid_organization", "Organization is not active in the tenant.")
            unit = None
            if data.get("unit_id"):
                # Organizational units are FORCE-RLS-visible only under an
                # organisation context, so resolve the unit under the named
                # (or active-session) organisation. A unit scope with no
                # resolvable organisation cannot be validated and is denied.
                unit_org_id = (
                    organization.id
                    if organization is not None
                    else (request.organization.id if request.organization else None)
                )
                if unit_org_id is None:
                    return _err(
                        "invalid_unit",
                        "Unit scope requires an organisation context.",
                    )
                with tenant_context(request.tenant.id, unit_org_id):
                    unit = OrganizationalUnit.objects.filter(
                        id=data["unit_id"], tenant=request.tenant
                    ).first()
                if unit is None:
                    return _err("invalid_unit", "Unit does not belong to the active tenant.")
                if unit.status != OrganizationalUnit.Status.ACTIVE:
                    return _err("invalid_unit", "Unit is not active.")
                if organization is not None and str(unit.organization_id) != str(organization.id):
                    return _err("invalid_unit", "Unit does not belong to the named organization.")
                organization = unit.organization
                if organization.status != Organization.Status.ACTIVE:
                    return _err("invalid_organization", "Organization is not active in the tenant.")
        with tenant_context(request.tenant.id, organization.id if organization else None):
            role = (
                Role.objects.filter(
                    id=data["role_id"], tenant=request.tenant, status=Role.Status.ACTIVE
                )
                .prefetch_related("role_permissions__permission")
                .first()
            )
            if role is None:
                return _err("invalid_role", "Role is not active in the tenant.")
            if role.organization_id and (
                organization is None or role.organization_id != organization.id
            ):
                return _err(
                    "role_scope_mismatch", "Organization role must be assigned in its organization."
                )
            if organization is not None:
                member_org = OrganizationMembership.objects.filter(
                    tenant=request.tenant,
                    organization=organization,
                    user=membership.user,
                    is_active=True,
                ).first()
                if member_org is None:
                    return _err(
                        "organization_membership_required",
                        "Target user is not an active organization member.",
                    )
            role_permissions = {item.permission.code for item in role.role_permissions.all()}
            actor_permissions = grantable_permission_codes(
                user=request.user,
                tenant=request.tenant,
                membership=request.tenant_membership,
                organization=organization,
                target_unit=unit,
            )
            if not role_permissions.issubset(actor_permissions):
                return _err(
                    "privilege_escalation_blocked",
                    "You cannot grant permissions you do not hold.",
                    status.HTTP_403_FORBIDDEN,
                )
            scope = ensure_scope(
                request.tenant,
                data["scope_type"],
                organization,
                label=(
                    f"{data['scope_type']}:"
                    f"{organization.code if organization else request.tenant.slug}"
                ),
                unit=unit,
            )
            existing = RoleAssignment.objects.filter(
                tenant=request.tenant,
                membership=membership,
                role=role,
                scope=scope,
                status=RoleAssignment.Status.ACTIVE,
            ).first()
            if existing is not None:
                return _err(
                    "assignment_exists",
                    "This role assignment already exists.",
                    status.HTTP_409_CONFLICT,
                )
            is_unit_sensitive = data["scope_type"] == AccessScope.ScopeType.UNIT and bool(
                sensitive_codes(role_permissions)
            )
            if is_unit_sensitive:
                reason = (data.get("reason") or "").strip()
                if not reason:
                    return _err(
                        "reason_required",
                        "A reason is required to propose a sensitive unit-scoped assignment.",
                    )
                with transaction.atomic():
                    change = propose_change(
                        tenant=request.tenant,
                        organization=organization,
                        change_type=GovernanceChange.ChangeType.ASSIGNMENT_CREATE,
                        target_type="role_assignment",
                        target_id="",
                        before=None,
                        after={
                            "membership_id": str(membership.id),
                            "role_id": str(role.id),
                            "scope_type": "unit",
                            "unit_id": str(unit.id),
                            "organization_id": str(organization.id),
                            "effective_from": data.get("effective_from").isoformat()
                            if data.get("effective_from")
                            else None,
                            "effective_to": data.get("effective_to").isoformat()
                            if data.get("effective_to")
                            else None,
                        },
                        reason=reason,
                        maker=request.user,
                        effective_at=data.get("effective_at"),
                        expected_version=unit.version,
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
                    .select_related("membership__user", "role", "scope", "scope__unit")
                    .get()
                )
                serialized = serialize_assignment(assignment)
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.assignment.create",
                    target_type="role_assignment",
                    target_id=assignment.id,
                    after=serialized,
                    correlation_id=getattr(request, "correlation_id", ""),
                )
                enqueue_event(
                    tenant=request.tenant,
                    event_type="authorization.assignment.created",
                    aggregate_type="role_assignment",
                    aggregate_id=assignment.id,
                    payload=serialized,
                    correlation_id=getattr(request, "correlation_id", ""),
                )
        return Response(serialized, status=status.HTTP_201_CREATED)


class AssignmentVersionSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(required=False, allow_null=True)


def _transition(request, assignment_id, verb):
    serializer = AssignmentVersionSerializer(data=request.data or {})
    serializer.is_valid(raise_exception=True)
    expected = serializer.validated_data.get("expected_version")
    with tenant_context(
        request.tenant.id, request.organization.id if request.organization else None
    ):
        assignment = (
            RoleAssignment.objects.filter(id=assignment_id, tenant=request.tenant)
            .select_related("membership__user", "role", "scope", "scope__unit")
            .first()
        )
        if assignment is None:
            return _err(
                "not_found",
                "Role assignment was not found in the active tenant.",
                status.HTTP_404_NOT_FOUND,
            )
        if expected is not None and expected != assignment.version:
            return _err(
                "version_conflict",
                "Assignment was modified concurrently.",
                status.HTTP_409_CONFLICT,
            )
        if verb == "suspend" and assignment.status == RoleAssignment.Status.SUSPENDED:
            return Response(serialize_assignment(assignment))
        if verb == "revoke" and assignment.status == RoleAssignment.Status.REVOKED:
            return Response(serialize_assignment(assignment))
        if assignment.status == RoleAssignment.Status.REVOKED:
            return _err("invalid_state", "Assignment is already revoked.", status.HTTP_409_CONFLICT)
        before = serialize_assignment(assignment)
        with transaction.atomic():
            locked = RoleAssignment.objects.select_for_update().filter(id=assignment.id).first()
            if locked is None:
                return _err(
                    "not_found",
                    "Role assignment was not found in the active tenant.",
                    status.HTTP_404_NOT_FOUND,
                )
            if expected is not None and expected != locked.version:
                return _err(
                    "version_conflict",
                    "Assignment was modified concurrently.",
                    status.HTTP_409_CONFLICT,
                )
            if verb == "suspend":
                locked.status = RoleAssignment.Status.SUSPENDED
                action = "authorization.assignment.suspend"
                event_type = "authorization.assignment.suspended"
            else:
                locked.status = RoleAssignment.Status.REVOKED
                locked.effective_to = locked.effective_to or timezone.now()
                action = "authorization.assignment.revoke"
                event_type = "authorization.assignment.revoked"
            locked.version += 1
            locked.save(update_fields=["status", "effective_to", "version", "updated_at"])
            locked = (
                RoleAssignment.objects.filter(id=locked.id)
                .select_related("membership__user", "role", "scope", "scope__unit")
                .get()
            )
            serialized = serialize_assignment(locked)
            record_audit_event(
                tenant=request.tenant,
                actor=request.user,
                action=action,
                target_type="role_assignment",
                target_id=locked.id,
                before=before,
                after=serialized,
                correlation_id=getattr(request, "correlation_id", ""),
            )
            enqueue_event(
                tenant=request.tenant,
                event_type=event_type,
                aggregate_type="role_assignment",
                aggregate_id=locked.id,
                payload=serialized,
                correlation_id=getattr(request, "correlation_id", ""),
            )
        return Response(serialized)


class AssignmentRevokeView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_ASSIGNMENT_MANAGE
    direct_authorization_only = True

    @extend_schema(
        tags=["authorization"],
        request=AssignmentVersionSerializer,
        responses={200: AssignmentSchema},
        description="Revoke an assignment immediately (Tier-1).",
    )
    def post(self, request, assignment_id):
        return _transition(request, assignment_id, "revoke")


class AssignmentSuspendView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_ASSIGNMENT_MANAGE
    direct_authorization_only = True

    @extend_schema(
        tags=["authorization"],
        request=AssignmentVersionSerializer,
        responses={200: AssignmentSchema},
        description="Suspend an assignment immediately (Tier-1).",
    )
    def post(self, request, assignment_id):
        return _transition(request, assignment_id, "suspend")
