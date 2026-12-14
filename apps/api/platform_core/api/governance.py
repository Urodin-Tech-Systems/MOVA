"""Tier-2 governance queue + effective-access inspection (D2.5, ADR-034).

Read-only inspection never mutates. Legacy delegation grants are reported
and tagged ``legacy_delegation`` -- never hidden (PO 4.4; ADR-030 fix is D3).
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
from platform_core.authorization.governance import (
    MANAGE_PERMISSION_BY_TYPE,
    GovernanceError,
    apply_change,
    boundary_path_ids,
    checker_authorized,
    propose_change,
    serialize_change,
)
from platform_core.authorization.models import GovernanceChange, RoleAssignment
from platform_core.authorization.permissions import (
    ACTION_ASSIGNMENT_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.authorization.registry import PERMISSIONS
from platform_core.authorization.services import (
    evaluate_authorization,
    explain_grants,
    organization_membership_for,
)
from platform_core.events.service import enqueue_event
from platform_core.identity.models import TenantMembership
from platform_core.organizations.models import Organization, OrganizationalUnit
from platform_core.tenants.context import tenant_context


def _error(code, message, http_status=status.HTTP_400_BAD_REQUEST, details=None):
    body = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return Response(body, status=http_status)


class GovernanceChangeSchema(serializers.Serializer):
    id = serializers.UUIDField()
    change_type = serializers.CharField()
    target_type = serializers.CharField()
    target_id = serializers.CharField(allow_null=True)
    organization_id = serializers.UUIDField(allow_null=True)
    before = serializers.JSONField(allow_null=True)
    after = serializers.JSONField(allow_null=True)
    preview = serializers.JSONField()
    reason = serializers.CharField()
    maker_id = serializers.UUIDField()
    checker_id = serializers.UUIDField(allow_null=True)
    status = serializers.CharField()
    effective_at = serializers.DateTimeField(allow_null=True)
    expected_version = serializers.IntegerField(allow_null=True)
    version = serializers.IntegerField()
    failure_reason = serializers.CharField()
    decided_at = serializers.DateTimeField(allow_null=True)
    applied_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField(allow_null=True)


class GovernanceListResponseSerializer(serializers.Serializer):
    results = GovernanceChangeSchema(many=True)


class GovernanceProposeSerializer(serializers.Serializer):
    change_type = serializers.ChoiceField(choices=GovernanceChange.ChangeType.choices)
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    target_id = serializers.UUIDField(required=False, allow_null=True)
    unit_id = serializers.UUIDField(required=False, allow_null=True)
    sensitive_boundary = serializers.BooleanField(required=False)
    reason = serializers.CharField()
    effective_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("A reason is required for Tier-2 changes.")
        return value


class GovernanceListCreateView(APIView):
    """Generic proposal endpoint (sensitive-boundary is the main caller;
    role/assignment sensitive creations route through their own APIs)."""

    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        if request.method == "POST":
            change_type = (request.data or {}).get("change_type", "")
            self.required_action = MANAGE_PERMISSION_BY_TYPE.get(change_type)
        else:
            self.required_action = ACTION_ASSIGNMENT_READ
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["authorization"],
        responses={200: GovernanceListResponseSerializer},
        description="List Tier-2 governance changes visible in the active tenant.",
    )
    def get(self, request):
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            changes = GovernanceChange.objects.filter(tenant=request.tenant).order_by(
                "-created_at"
            )[:200]
            return Response({"results": [serialize_change(c) for c in changes]})

    @extend_schema(
        tags=["authorization"],
        request=GovernanceProposeSerializer,
        responses={202: GovernanceChangeSchema},
        description="Propose a Tier-2 sensitive-boundary change (maker-checker).",
    )
    def post(self, request):
        if not getattr(self, "required_action", None):
            return _error("invalid_change_type", "Unsupported governance change type.")
        serializer = GovernanceProposeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data["change_type"] != GovernanceChange.ChangeType.SENSITIVE_BOUNDARY:
            return _error(
                "invalid_change_type",
                "Generic proposals are limited to sensitive_boundary in D2; "
                "role and assignment sensitive changes are proposed via their APIs.",
            )
        if data.get("sensitive_boundary") is None or not data.get("unit_id"):
            return _error("validation_error", "unit_id and sensitive_boundary are required.")
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            unit = OrganizationalUnit.objects.filter(
                id=data["unit_id"], tenant=request.tenant
            ).first()
            if unit is None:
                return _error(
                    "not_found",
                    "Unit was not found in the active tenant.",
                    status.HTTP_404_NOT_FOUND,
                )
            organization = unit.organization
            before = {
                "unit_id": str(unit.id),
                "code": unit.code,
                "sensitive_boundary": unit.sensitive_boundary,
                "version": unit.version,
            }
            after = {
                "unit_id": str(unit.id),
                "code": unit.code,
                "sensitive_boundary": bool(data["sensitive_boundary"]),
                "version": unit.version,
            }
            with transaction.atomic():
                change = propose_change(
                    tenant=request.tenant,
                    organization=organization,
                    change_type=data["change_type"],
                    target_type="organizational_unit",
                    target_id=unit.id,
                    before=before,
                    after=after,
                    reason=data["reason"],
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
        return Response(serialize_change(change), status=status.HTTP_202_ACCEPTED)


class GovernanceDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    expected_version = serializers.IntegerField(required=False, allow_null=True)


def _decide(request, change_id, verb):
    with tenant_context(
        request.tenant.id, request.organization.id if request.organization else None
    ):
        change = GovernanceChange.objects.filter(id=change_id, tenant=request.tenant).first()
        if change is None:
            return _error("not_found", "Governance change not found.", status.HTTP_404_NOT_FOUND)
        manage_code = MANAGE_PERMISSION_BY_TYPE.get(change.change_type, "")
        # Re-evaluate the checker's own authority for this change type.
        membership = getattr(request, "tenant_membership", None)
        org_membership = getattr(request, "organization_membership", None)
        if change.organization_id and (
            org_membership is None
            or str(org_membership.organization_id) != str(change.organization_id)
        ):
            org_membership = (
                organization_membership_for(
                    user=request.user, tenant=request.tenant, organization=change.organization
                )
                if change.organization
                else None
            )
        decision = evaluate_authorization(
            user=request.user,
            permission_code=manage_code,
            tenant=request.tenant,
            organization=change.organization,
            membership=membership,
            organization_membership=org_membership,
        )
        if not decision.allowed:
            return _error(
                "permission_denied",
                "You do not hold the required manage permission.",
                status.HTTP_403_FORBIDDEN,
            )
        serializer = GovernanceDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        expected = serializer.validated_data.get("expected_version")
        if expected is not None and expected != change.version:
            return _error(
                "version_conflict",
                "Governance change was modified concurrently.",
                status.HTTP_409_CONFLICT,
            )
        if verb == "cancel":
            if str(change.maker_id) != str(request.user.id):
                return _error(
                    "forbidden", "Only the maker can cancel a proposal.", status.HTTP_403_FORBIDDEN
                )
            if change.status != GovernanceChange.Status.PENDING:
                return _error(
                    "invalid_state",
                    "Only pending proposals can be cancelled.",
                    status.HTTP_409_CONFLICT,
                )
            with transaction.atomic():
                change.status = GovernanceChange.Status.CANCELLED
                change.version += 1
                change.save(update_fields=["status", "version", "updated_at"])
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.governance.cancel",
                    target_type="governance_change",
                    target_id=change.id,
                    after=serialize_change(change),
                    correlation_id=getattr(request, "correlation_id", ""),
                    source="governance",
                )
                enqueue_event(
                    tenant=request.tenant,
                    event_type="authorization.governance.cancelled",
                    aggregate_type="governance_change",
                    aggregate_id=change.id,
                    payload=serialize_change(change),
                    correlation_id=getattr(request, "correlation_id", ""),
                )
            return Response(serialize_change(change))
        # approve / reject require separation of duties
        if str(change.maker_id) == str(request.user.id):
            return _error(
                "maker_checker_violation",
                "The maker cannot approve or reject their own proposal.",
                status.HTTP_403_FORBIDDEN,
            )
        if verb == "reject":
            if change.status != GovernanceChange.Status.PENDING:
                return _error(
                    "invalid_state",
                    "Only pending proposals can be rejected.",
                    status.HTTP_409_CONFLICT,
                )
            with transaction.atomic():
                change.status = GovernanceChange.Status.REJECTED
                change.checker = request.user
                change.decided_at = timezone.now()
                change.version += 1
                change.save(
                    update_fields=["status", "checker", "decided_at", "version", "updated_at"]
                )
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="authorization.governance.reject",
                    target_type="governance_change",
                    target_id=change.id,
                    after=serialize_change(change),
                    correlation_id=getattr(request, "correlation_id", ""),
                    source="governance",
                )
                enqueue_event(
                    tenant=request.tenant,
                    event_type="authorization.governance.rejected",
                    aggregate_type="governance_change",
                    aggregate_id=change.id,
                    payload=serialize_change(change),
                    correlation_id=getattr(request, "correlation_id", ""),
                )
            return Response(serialize_change(change))
        # approve
        if change.status not in (GovernanceChange.Status.PENDING, GovernanceChange.Status.APPROVED):
            return _error(
                "invalid_state",
                "Change cannot be approved in its current state.",
                status.HTTP_409_CONFLICT,
            )
        target_unit = None
        if change.change_type == GovernanceChange.ChangeType.SENSITIVE_BOUNDARY:
            target_unit = OrganizationalUnit.objects.filter(
                id=(change.after or {}).get("unit_id")
            ).first()
            if not checker_authorized(change, request.user, target_unit=target_unit):
                return _error(
                    "permission_denied",
                    "Checker lacks structure management authority.",
                    status.HTTP_403_FORBIDDEN,
                )
        elif not checker_authorized(change, request.user):
            return _error(
                "permission_denied",
                "Checker lacks the required manage permission.",
                status.HTTP_403_FORBIDDEN,
            )
        with transaction.atomic():
            locked = GovernanceChange.objects.select_for_update().get(id=change.id)
            locked.status = GovernanceChange.Status.APPROVED
            locked.checker = request.user
            locked.decided_at = timezone.now()
            locked.version += 1
            locked.save(update_fields=["status", "checker", "decided_at", "version", "updated_at"])
            change = locked
        now = timezone.now()
        if change.effective_at and change.effective_at > now:
            record_audit_event(
                tenant=request.tenant,
                actor=request.user,
                action="authorization.governance.approve",
                target_type="governance_change",
                target_id=change.id,
                after=serialize_change(change),
                correlation_id=getattr(request, "correlation_id", ""),
                source="governance",
            )
            enqueue_event(
                tenant=request.tenant,
                event_type="authorization.governance.approved",
                aggregate_type="governance_change",
                aggregate_id=change.id,
                payload=serialize_change(change),
                correlation_id=getattr(request, "correlation_id", ""),
            )
            return Response(serialize_change(change))
        try:
            apply_change(change, request.user)
        except GovernanceError as exc:
            with transaction.atomic():
                failed = GovernanceChange.objects.get(id=change.id)
                failed.status = GovernanceChange.Status.APPLY_FAILED
                failed.failure_reason = f"{exc.code}: {exc.message}"
                failed.version += 1
                failed.save(update_fields=["status", "failure_reason", "version", "updated_at"])
            return _error(exc.code, exc.message, exc.status)
        with transaction.atomic():
            applied = GovernanceChange.objects.get(id=change.id)
            applied.status = GovernanceChange.Status.APPLIED
            applied.applied_at = timezone.now()
            applied.version += 1
            applied.save(update_fields=["status", "applied_at", "version", "updated_at"])
            record_audit_event(
                tenant=request.tenant,
                actor=request.user,
                action="authorization.governance.apply",
                target_type="governance_change",
                target_id=change.id,
                after=serialize_change(applied),
                correlation_id=getattr(request, "correlation_id", ""),
                source="governance",
            )
            enqueue_event(
                tenant=request.tenant,
                event_type="authorization.governance.applied",
                aggregate_type="governance_change",
                aggregate_id=change.id,
                payload=serialize_change(applied),
                correlation_id=getattr(request, "correlation_id", ""),
            )
            change = applied
        return Response(serialize_change(change))


class GovernanceApproveView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext]

    @extend_schema(
        tags=["authorization"],
        request=GovernanceDecisionSerializer,
        responses={200: GovernanceChangeSchema},
    )
    def post(self, request, change_id):
        return _decide(request, change_id, "approve")


class GovernanceRejectView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext]

    @extend_schema(
        tags=["authorization"],
        request=GovernanceDecisionSerializer,
        responses={200: GovernanceChangeSchema},
    )
    def post(self, request, change_id):
        return _decide(request, change_id, "reject")


class GovernanceCancelView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext]

    @extend_schema(
        tags=["authorization"],
        request=GovernanceDecisionSerializer,
        responses={200: GovernanceChangeSchema},
    )
    def post(self, request, change_id):
        return _decide(request, change_id, "cancel")


class GovernanceApplyView(APIView):
    """Apply an approved change whose effective date has arrived."""

    permission_classes = [IsAuthenticated, HasTenantContext]

    @extend_schema(
        tags=["authorization"],
        request=GovernanceDecisionSerializer,
        responses={200: GovernanceChangeSchema},
    )
    def post(self, request, change_id):
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            change = GovernanceChange.objects.filter(id=change_id, tenant=request.tenant).first()
            if change is None:
                return _error(
                    "not_found", "Governance change not found.", status.HTTP_404_NOT_FOUND
                )
            if change.status != GovernanceChange.Status.APPROVED:
                return _error(
                    "invalid_state",
                    "Only approved changes can be applied.",
                    status.HTTP_409_CONFLICT,
                )
            if change.effective_at and change.effective_at > timezone.now():
                return _error(
                    "not_yet_effective", "Change is not yet effective.", status.HTTP_409_CONFLICT
                )
            if not checker_authorized(change, request.user):
                return _error(
                    "permission_denied",
                    "You lack the required manage permission.",
                    status.HTTP_403_FORBIDDEN,
                )
            try:
                apply_change(change, request.user)
            except GovernanceError as exc:
                with transaction.atomic():
                    failed = GovernanceChange.objects.get(id=change.id)
                    failed.status = GovernanceChange.Status.APPLY_FAILED
                    failed.failure_reason = f"{exc.code}: {exc.message}"
                    failed.version += 1
                    failed.save(update_fields=["status", "failure_reason", "version", "updated_at"])
                return _error(exc.code, exc.message, exc.status)
            with transaction.atomic():
                applied = GovernanceChange.objects.get(id=change.id)
                applied.status = GovernanceChange.Status.APPLIED
                applied.applied_at = timezone.now()
                applied.version += 1
                applied.save(update_fields=["status", "applied_at", "version", "updated_at"])
                change = applied
            return Response(serialize_change(change))


class EffectiveAccessSchema(serializers.Serializer):
    user = serializers.DictField()
    tenant_id = serializers.UUIDField()
    organization_id = serializers.UUIDField(allow_null=True)
    permission = serializers.CharField(allow_null=True)
    allowed = serializers.BooleanField(allow_null=True)
    reason = serializers.CharField(allow_null=True)
    target_unit_id = serializers.UUIDField(allow_null=True)
    grants = serializers.ListField(child=serializers.DictField())
    permission_codes = serializers.ListField(child=serializers.CharField())
    assignments = serializers.ListField(child=serializers.DictField())
    legacy_delegation_limited = serializers.BooleanField()


class EffectiveAccessView(APIView):
    """Read-only effective-access explanation (D2.5). Never mutates."""

    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_ASSIGNMENT_READ

    @extend_schema(
        tags=["authorization"],
        responses={200: EffectiveAccessSchema},
        description="Explain effective access (read-only; delegation tagged).",
    )
    def get(self, request):
        user_id = request.query_params.get("user_id")
        if not user_id:
            return _error("validation_error", "user_id is required.")
        permission = request.query_params.get("permission") or None
        if permission and permission not in PERMISSIONS:
            return _error("unknown_permission", "Unknown permission code.")
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            membership = (
                TenantMembership.objects.filter(id=user_id, tenant=request.tenant)
                .select_related("user")
                .first()
                or TenantMembership.objects.filter(user_id=user_id, tenant=request.tenant)
                .select_related("user")
                .first()
            )
            if membership is None:
                return _error(
                    "not_found",
                    "User was not found in the active tenant.",
                    status.HTTP_404_NOT_FOUND,
                )
            organization = None
            org_param = request.query_params.get("organization_id")
            if org_param:
                organization = Organization.objects.filter(
                    id=org_param, tenant=request.tenant
                ).first()
                if organization is None:
                    return _error(
                        "not_found", "Organization was not found.", status.HTTP_404_NOT_FOUND
                    )
            elif request.organization:
                organization = request.organization
            org_membership = None
            if organization is not None:
                org_membership = organization_membership_for(
                    user=membership.user, tenant=request.tenant, organization=organization
                )
                if org_membership is None:
                    return _error(
                        "not_found",
                        "User is not a member of the requested organization.",
                        status.HTTP_404_NOT_FOUND,
                    )
                # Cross-organization probes must not leak: actor needs either
                # membership of the target org or a tenant-scope grant.
                actor_org = getattr(request, "organization", None)
                if actor_org is None or str(actor_org.id) != str(organization.id):
                    actor_membership = getattr(request, "tenant_membership", None)
                    actor_org_membership = organization_membership_for(
                        user=request.user, tenant=request.tenant, organization=organization
                    )
                    tenant_check = evaluate_authorization(
                        user=request.user,
                        permission_code=ACTION_ASSIGNMENT_READ,
                        tenant=request.tenant,
                        organization=None,
                        membership=actor_membership,
                        organization_membership=None,
                    )
                    if not tenant_check.allowed and actor_org_membership is None:
                        return _error(
                            "not_found",
                            "User was not found in the accessible organization.",
                            status.HTTP_404_NOT_FOUND,
                        )
            target_unit = None
            unit_param = request.query_params.get("unit_id")
            if unit_param:
                target_unit = OrganizationalUnit.objects.filter(
                    id=unit_param, tenant=request.tenant
                ).first()
                if target_unit is None:
                    return _error("not_found", "Unit was not found.", status.HTTP_404_NOT_FOUND)
                if organization is not None and str(target_unit.organization_id) != str(
                    organization.id
                ):
                    return _error(
                        "not_found",
                        "Unit is not in the requested organization.",
                        status.HTTP_404_NOT_FOUND,
                    )
                if organization is None:
                    organization = target_unit.organization
                    org_membership = organization_membership_for(
                        user=membership.user, tenant=request.tenant, organization=organization
                    )
            now = timezone.now()
            at_param = request.query_params.get("at")
            if at_param:
                from django.utils.dateparse import parse_datetime

                parsed = parse_datetime(at_param)
                if parsed is not None:
                    now = parsed
            explained = explain_grants(
                user=membership.user,
                tenant=request.tenant,
                membership=membership,
                organization=organization,
                organization_membership=org_membership,
                now=now,
                target_unit=target_unit,
            )
            allowed = None
            reason = None
            if permission:
                decision = evaluate_authorization(
                    user=membership.user,
                    permission_code=permission,
                    tenant=request.tenant,
                    organization=organization,
                    membership=membership,
                    organization_membership=org_membership,
                    now=now,
                    target_unit=target_unit,
                )
                allowed = decision.allowed
                reason = decision.reason
            assignments = []
            for a in RoleAssignment.objects.filter(
                tenant=request.tenant, membership=membership
            ).select_related("role", "scope", "scope__unit"):
                assignments.append(
                    {
                        "id": str(a.id),
                        "role_code": a.role.code,
                        "status": a.status,
                        "scope_type": a.scope.scope_type,
                        "organization_id": str(a.scope.organization_id)
                        if a.scope.organization_id
                        else None,
                        "unit_id": str(a.scope.unit_id) if a.scope.unit_id else None,
                        "unit_code": a.scope.unit.code
                        if a.scope.unit_id and a.scope.unit
                        else None,
                        "version": a.version,
                    }
                )
            boundary_ids = []
            if target_unit is not None and organization is not None:
                # Path evidence relative to the deepest relevant scope is in
                # per-grant rows; also expose target-side boundary path.
                boundary_ids = list(
                    boundary_path_ids(target_unit.id, target_unit, organization.id, now)
                )
            payload = {
                "user": {"id": str(membership.user_id), "email": membership.user.email},
                "tenant_id": str(request.tenant.id),
                "organization_id": str(organization.id) if organization else None,
                "permission": permission,
                "allowed": allowed,
                "reason": reason,
                "target_unit_id": str(target_unit.id) if target_unit else None,
                "boundary_unit_ids": boundary_ids,
                "grants": explained["grants"],
                "permission_codes": explained["permission_codes"],
                "assignments": assignments,
                "legacy_delegation_limited": True,
                "legacy_delegation_note": (
                    "Legacy delegation grants (ADR-030) are tagged "
                    "legacy_delegation and included; redesign is D3."
                ),
            }
        return Response(payload)
