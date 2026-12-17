"""DelegationGrant lifecycle APIs (D3.5, ADR-030).

Authenticated, tenant-isolated, direct-only for administration. The
shared lifecycle service (``delegation_service``) owns every transition;
these views only frame requests, map errors and shape responses.
Sensitive grants are proposed to the existing Tier-2 governance queue
at creation (202); approval/rejection happen through the existing
governance endpoints with direct-only checker authority (D3.1).
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.authorization.delegation_service import (
    DelegationLifecycleError,
    accept_grant,
    create_grant,
    reactivate_grant,
    refresh_grant,
    revoke_grant,
    serialize_grant,
    suspend_grant,
    withdraw_grant,
)
from platform_core.authorization.governance import serialize_change
from platform_core.authorization.models import AccessScope, DelegationGrant
from platform_core.authorization.permissions import (
    ACTION_DELEGATION_MANAGE,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.authorization.services import evaluate_authorization
from platform_core.tenants.context import tenant_context


def _error(exc: DelegationLifecycleError):
    body = {"error": {"code": exc.code, "message": exc.message}}
    if exc.details is not None:
        body["error"]["details"] = exc.details
    return Response(body, status=exc.status)


def _err(code, message, http_status=status.HTTP_400_BAD_REQUEST):
    return Response({"error": {"code": code, "message": message}}, status=http_status)


class DelegationScopeSchema(serializers.Serializer):
    type = serializers.CharField()
    organization_id = serializers.UUIDField(allow_null=True)
    unit_id = serializers.UUIDField(allow_null=True, required=False)
    unit_code = serializers.CharField(allow_null=True, required=False)


class DelegationGrantSchema(serializers.Serializer):
    id = serializers.UUIDField()
    organization_id = serializers.UUIDField(allow_null=True)
    delegator_id = serializers.UUIDField()
    delegator_email = serializers.CharField(allow_null=True)
    recipient_id = serializers.UUIDField()
    recipient_email = serializers.CharField(allow_null=True)
    source_assignment_id = serializers.UUIDField()
    scope = DelegationScopeSchema()
    permission_codes = serializers.ListField(child=serializers.CharField())
    sensitive_permission_codes = serializers.ListField(child=serializers.CharField())
    has_sensitive_permissions = serializers.BooleanField()
    status = serializers.CharField()
    lifecycle_state = serializers.CharField()
    acceptance_required = serializers.BooleanField()
    accepted_by_id = serializers.UUIDField(allow_null=True)
    accepted_at = serializers.DateTimeField(allow_null=True)
    governance_change_id = serializers.UUIDField(allow_null=True)
    governance_status = serializers.CharField(allow_null=True)
    governance_approved_by_id = serializers.UUIDField(allow_null=True)
    governance_approved_at = serializers.DateTimeField(allow_null=True)
    suspended_by_id = serializers.UUIDField(allow_null=True)
    suspended_at = serializers.DateTimeField(allow_null=True)
    revoked_by_id = serializers.UUIDField(allow_null=True)
    revoked_at = serializers.DateTimeField(allow_null=True)
    withdrawn_by_id = serializers.UUIDField(allow_null=True)
    withdrawn_at = serializers.DateTimeField(allow_null=True)
    status_reason = serializers.CharField()
    effective_from = serializers.DateTimeField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    reason = serializers.CharField()
    created_by_id = serializers.UUIDField(allow_null=True)
    version = serializers.IntegerField()
    created_at = serializers.DateTimeField(allow_null=True)
    updated_at = serializers.DateTimeField(allow_null=True)


class DelegationGrantListResponseSerializer(serializers.Serializer):
    results = DelegationGrantSchema(many=True)


class DelegationGrantCreateSerializer(serializers.Serializer):
    # Whitelist only: status/accepted_*/governance/tenant/audit fields are
    # server-derived and any client-supplied values are ignored.
    recipient_membership_id = serializers.UUIDField()
    source_assignment_id = serializers.UUIDField()
    scope_type = serializers.ChoiceField(
        choices=[
            AccessScope.ScopeType.TENANT,
            AccessScope.ScopeType.ORGANIZATION,
            AccessScope.ScopeType.UNIT,
        ]
    )
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    unit_id = serializers.UUIDField(required=False, allow_null=True)
    permission_codes = serializers.ListField(
        child=serializers.CharField(max_length=128), allow_empty=False
    )
    reason = serializers.CharField()
    effective_from = serializers.DateTimeField(required=False, allow_null=True)
    expires_at = serializers.DateTimeField()

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("A reason is required for delegation grants.")
        return value

    def validate(self, attrs):
        scope_type = attrs["scope_type"]
        if scope_type == AccessScope.ScopeType.ORGANIZATION and not (
            attrs.get("organization_id") or attrs.get("unit_id")
        ):
            raise serializers.ValidationError(
                {"organization_id": "Organization scope requires an organization."}
            )
        if attrs.get("unit_id") and scope_type != AccessScope.ScopeType.UNIT:
            raise serializers.ValidationError(
                {"unit_id": "Only unit scope may name a unit."}
            )
        if scope_type == AccessScope.ScopeType.UNIT and not attrs.get("unit_id"):
            raise serializers.ValidationError({"unit_id": "Unit scope requires a unit."})
        effective_from = attrs.get("effective_from")
        if effective_from and attrs["expires_at"] <= effective_from:
            raise serializers.ValidationError(
                {"expires_at": "Expiry must be after effective-from."}
            )
        return attrs


class DelegationActionSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    expected_version = serializers.IntegerField(required=False, allow_null=True)


def _direct_can_manage(request) -> bool:
    with tenant_context(
        request.tenant.id, request.organization.id if request.organization else None
    ):
        return evaluate_authorization(
            user=request.user,
            permission_code=ACTION_DELEGATION_MANAGE,
            tenant=request.tenant,
            organization=request.organization,
            membership=getattr(request, "tenant_membership", None),
            organization_membership=getattr(request, "organization_membership", None),
            include_delegation=False,
        ).allowed


def _visible_queryset(request):
    grants = DelegationGrant.objects.filter(tenant=request.tenant)
    if not _direct_can_manage(request):
        grants = grants.filter(
            Q(delegator_id=request.user.id) | Q(recipient_id=request.user.id)
        )
    return grants


def _fetch_visible(request, grant_id):
    return (
        _visible_queryset(request)
        .filter(id=grant_id)
        .select_related(
            "delegator", "recipient", "scope", "scope__unit", "governance_change"
        )
        .prefetch_related("grant_permissions__permission")
        .first()
    )


class DelegationGrantListCreateView(APIView):
    # Party-scoped reads: any authenticated tenant member may list grants
    # they gave or received; direct delegation.manage holders additionally
    # see the tenant-wide list (enforced in _visible_queryset). No blanket
    # read-permission gate, so recipients can always see their own grants.
    # Creation is direct-only delegation.manage (D3.1).
    def get_permissions(self):
        permissions = [IsAuthenticated(), HasTenantContext()]
        if self.request.method != "GET":
            permissions.append(HasActionPermission())
        return permissions

    def initial(self, request, *args, **kwargs):
        if request.method != "GET":
            self.required_action = ACTION_DELEGATION_MANAGE
            self.direct_authorization_only = True
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["authorization"],
        responses={200: DelegationGrantListResponseSerializer},
        description="List delegation grants visible to the caller in the active tenant.",
    )
    def get(self, request):
        params = request.query_params
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            grants = _visible_queryset(request)
            if params.get("status"):
                grants = grants.filter(status=params["status"])
            if params.get("recipient_id"):
                grants = grants.filter(recipient_id=params["recipient_id"])
            if params.get("delegator_id"):
                grants = grants.filter(delegator_id=params["delegator_id"])
            if params.get("organization_id"):
                grants = grants.filter(organization_id=params["organization_id"])
            if params.get("sensitive") in ("true", "false"):
                from platform_core.authorization.registry import PERMISSIONS

                sensitive_ids = [
                    g.id
                    for g in grants.prefetch_related("grant_permissions__permission")
                    if any(
                        PERMISSIONS.get(rp.permission.code)
                        and PERMISSIONS[rp.permission.code].is_sensitive
                        for rp in g.grant_permissions.all()
                    )
                ]
                if params["sensitive"] == "true":
                    grants = grants.filter(id__in=sensitive_ids)
                else:
                    grants = grants.exclude(id__in=sensitive_ids)
            if params.get("expiring_soon") == "true":
                now = timezone.now()
                grants = grants.filter(
                    expires_at__gt=now,
                    expires_at__lte=now + timedelta(days=7),
                    status__in=[
                        DelegationGrant.Status.PENDING,
                        DelegationGrant.Status.ACTIVE,
                        DelegationGrant.Status.SUSPENDED,
                    ],
                )
            grants = (
                grants.select_related(
                    "delegator", "recipient", "scope", "scope__unit", "governance_change"
                )
                .prefetch_related("grant_permissions__permission")
                .order_by("-created_at")[:200]
            )
            results = []
            for grant in grants:
                refreshed = refresh_grant(
                    grant,
                    actor=request.user,
                    correlation_id=getattr(request, "correlation_id", ""),
                )
                results.append(serialize_grant(refreshed))
        return Response({"results": results})

    @extend_schema(
        tags=["authorization"],
        request=DelegationGrantCreateSerializer,
        responses={201: DelegationGrantSchema, 202: DelegationGrantSchema},
        description="Create a delegation grant. Sensitive subsets need Tier-2 (202).",
    )
    def post(self, request):
        serializer = DelegationGrantCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            serialized, change = create_grant(
                actor=request.user,
                delegator_membership=request.tenant_membership,
                tenant=request.tenant,
                recipient_membership_id=data["recipient_membership_id"],
                source_assignment_id=data["source_assignment_id"],
                scope_type=data["scope_type"],
                organization_id=data.get("organization_id"),
                unit_id=data.get("unit_id"),
                session_organization_id=(
                    str(request.organization.id) if request.organization else None
                ),
                permission_codes=data["permission_codes"],
                reason=data["reason"],
                effective_from=data.get("effective_from"),
                expires_at=data["expires_at"],
                correlation_id=getattr(request, "correlation_id", ""),
            )
        except DelegationLifecycleError as exc:
            return _error(exc)
        if change is not None:
            payload = dict(serialized)
            payload["governance_change"] = serialize_change(change)
            return Response(payload, status=status.HTTP_202_ACCEPTED)
        return Response(serialized, status=status.HTTP_201_CREATED)


class DelegationGrantDetailView(APIView):
    # Party/manager visibility enforced in _fetch_visible (404 otherwise).
    permission_classes = [IsAuthenticated, HasTenantContext]

    @extend_schema(
        tags=["authorization"], responses={200: DelegationGrantSchema}
    )
    def get(self, request, grant_id):
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            grant = _fetch_visible(request, grant_id)
            if grant is None:
                return _err(
                    "not_found",
                    "Delegation grant was not found in the active tenant.",
                    status.HTTP_404_NOT_FOUND,
                )
            refreshed = refresh_grant(
                grant,
                actor=request.user,
                correlation_id=getattr(request, "correlation_id", ""),
            )
        return Response(serialize_grant(refreshed))


def _action(request, grant_id, verb):
    serializer = DelegationActionSerializer(data=request.data or {})
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    reason = (data.get("reason") or "").strip()
    if verb in ("suspend", "revoke") and not reason:
        return _err("reason_required", f"A reason is required to {verb} a delegation grant.")
    correlation = getattr(request, "correlation_id", "")
    try:
        with tenant_context(
            request.tenant.id, request.organization.id if request.organization else None
        ):
            # Probe under the session organization context (org-bound rows
            # are RLS-invisible without it on PostgreSQL), then operate
            # under the grant's own organization context below. Every
            # state/version decision is re-made on the locked row.
            probe = DelegationGrant.objects.filter(
                id=grant_id, tenant=request.tenant
            ).first()
            if probe is None:
                return _err(
                    "not_found",
                    "Delegation grant was not found in the active tenant.",
                    status.HTTP_404_NOT_FOUND,
                )
            org_id = str(probe.organization_id) if probe.organization_id else None
        with tenant_context(request.tenant.id, org_id):
            # Object-level visibility for party actions; manager actions are
            # additionally permission-gated by HasActionPermission.
            if verb in ("accept", "withdraw"):
                visible = (
                    DelegationGrant.objects.filter(
                        id=grant_id, tenant=request.tenant
                    )
                    .filter(
                        Q(delegator_id=request.user.id)
                        | Q(recipient_id=request.user.id)
                        | Q(id__in=_visible_queryset(request).values("id"))
                    )
                    .exists()
                )
                if not visible:
                    return _err(
                        "not_found",
                        "Delegation grant was not found in the active tenant.",
                        status.HTTP_404_NOT_FOUND,
                    )
            fn = {
                "accept": lambda: accept_grant(
                    tenant=request.tenant, actor=request.user, grant_id=grant_id,
                    expected_version=data.get("expected_version"),
                    correlation_id=correlation,
                ),
                "withdraw": lambda: withdraw_grant(
                    tenant=request.tenant, actor=request.user, grant_id=grant_id,
                    expected_version=data.get("expected_version"), reason=reason,
                    correlation_id=correlation,
                ),
                "suspend": lambda: suspend_grant(
                    tenant=request.tenant, actor=request.user, grant_id=grant_id,
                    reason=reason, expected_version=data.get("expected_version"),
                    correlation_id=correlation,
                ),
                "reactivate": lambda: reactivate_grant(
                    tenant=request.tenant, actor=request.user, grant_id=grant_id,
                    expected_version=data.get("expected_version"),
                    correlation_id=correlation,
                ),
                "revoke": lambda: revoke_grant(
                    tenant=request.tenant, actor=request.user, grant_id=grant_id,
                    reason=reason, expected_version=data.get("expected_version"),
                    correlation_id=correlation,
                ),
            }[verb]
            return Response(fn())
    except DelegationLifecycleError as exc:
        return _error(exc)


class DelegationGrantAcceptView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext]

    @extend_schema(
        tags=["authorization"],
        request=DelegationActionSerializer,
        responses={200: DelegationGrantSchema},
        description="Recipient acceptance (recipient only, server-recorded).",
    )
    def post(self, request, grant_id):
        return _action(request, grant_id, "accept")


class DelegationGrantWithdrawView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext]

    @extend_schema(
        tags=["authorization"],
        request=DelegationActionSerializer,
        responses={200: DelegationGrantSchema},
        description="Recipient withdrawal (distinct from administrative revocation).",
    )
    def post(self, request, grant_id):
        return _action(request, grant_id, "withdraw")


class _ManagerActionView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_DELEGATION_MANAGE
    direct_authorization_only = True
    verb = ""

    @extend_schema(
        tags=["authorization"],
        request=DelegationActionSerializer,
        responses={200: DelegationGrantSchema},
    )
    def post(self, request, grant_id):
        return _action(request, grant_id, self.verb)


class DelegationGrantSuspendView(_ManagerActionView):
    verb = "suspend"


class DelegationGrantReactivateView(_ManagerActionView):
    verb = "reactivate"


class DelegationGrantRevokeView(_ManagerActionView):
    verb = "revoke"
