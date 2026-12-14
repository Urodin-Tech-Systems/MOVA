"""D1 UnitAssignment + ReportingLine APIs."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.permissions import (
    ACTION_STRUCTURE_READ,
    ACTION_UNIT_ASSIGNMENT_MANAGE,
    ACTION_UNIT_ASSIGNMENT_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.events.service import enqueue_event
from platform_core.identity.assignment_service import (
    validate_assignment_overlap,
    validate_reporting_overlap,
)
from platform_core.identity.models import (
    OrganizationMembership,
    ReportingLine,
    TenantMembership,
    UnitAssignment,
    User,
)
from platform_core.organizations.models import OrganizationalUnit
from platform_core.tenants.context import tenant_context


def _err(message, code="validation_error", http=400):
    return Response({"error": {"code": code, "message": message}}, status=http)


def _clean(instance):
    try:
        instance.full_clean()
    except DjangoValidationError as exc:
        messages = []
        if hasattr(exc, "message_dict"):
            for vals in exc.message_dict.values():
                messages.extend(str(v) for v in vals)
        else:
            messages = [str(m) for m in exc.messages]
        return _err(messages[0] if messages else "Invalid data.")
    return None


def _org(request):
    org = getattr(request, "organization", None)
    if org is None:
        raise PermissionDenied("An active organization context is required.")
    return org


def _audit(request, action, target_type, target_id, before=None, after=None):
    record_audit_event(
        tenant=request.tenant,
        actor=request.user,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before=before,
        after=after,
        correlation_id=getattr(request, "correlation_id", ""),
        source="api",
    )


def _event(request, event_type, aggregate_id, payload, aggregate_type="unit_assignment"):
    enqueue_event(
        tenant=request.tenant,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        correlation_id=getattr(request, "correlation_id", ""),
    )


def serialize_assignment(a):
    return {
        "id": str(a.id),
        "user_id": str(a.user_id),
        "user_email": a.user.email,
        "unit_id": str(a.unit_id),
        "kind": a.kind,
        "is_primary": a.is_primary,
        "valid_from": a.valid_from.isoformat(),
        "valid_to": a.valid_to.isoformat() if a.valid_to else None,
        "status": a.status,
    }


class AssignmentOutSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    user_id = serializers.UUIDField()
    user_email = serializers.CharField()
    unit_id = serializers.UUIDField()
    kind = serializers.CharField()
    is_primary = serializers.BooleanField()
    valid_from = serializers.DateTimeField()
    valid_to = serializers.DateTimeField(allow_null=True)
    status = serializers.CharField()


class ReportingOutSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    user_id = serializers.UUIDField()
    user_email = serializers.CharField()
    manager_id = serializers.UUIDField()
    manager_email = serializers.CharField()
    unit_id = serializers.UUIDField(allow_null=True)
    line_type = serializers.CharField()
    valid_from = serializers.DateTimeField()
    valid_to = serializers.DateTimeField(allow_null=True)
    status = serializers.CharField()


class MemberSchema(serializers.Serializer):
    id = serializers.UUIDField()
    membership_id = serializers.UUIDField(required=False, allow_null=True)
    email = serializers.CharField()
    full_name = serializers.CharField()


class AssignmentSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    unit_id = serializers.UUIDField()
    kind = serializers.ChoiceField(
        choices=[c[0] for c in UnitAssignment.Kind.choices], required=False, default="member"
    )
    is_primary = serializers.BooleanField(required=False, default=False)
    valid_from = serializers.DateTimeField(required=False, allow_null=True)
    valid_to = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class AssignmentListCreateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_UNIT_ASSIGNMENT_MANAGE
            if request.method == "POST"
            else ACTION_UNIT_ASSIGNMENT_READ
        )
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["organization-structure"], responses={200: AssignmentOutSerializer(many=True)}
    )
    def get(self, request):
        org = _org(request)
        with tenant_context(request.tenant.id, org.id):
            qs = (
                UnitAssignment.objects.filter(organization=org)
                .select_related("user", "unit")
                .order_by("-valid_from")
            )
            if request.query_params.get("user_id"):
                qs = qs.filter(user_id=request.query_params["user_id"])
            if request.query_params.get("unit_id"):
                qs = qs.filter(unit_id=request.query_params["unit_id"])
            return Response([serialize_assignment(a) for a in qs])

    @extend_schema(
        tags=["organization-structure"],
        request=AssignmentSerializer,
        responses={201: AssignmentOutSerializer},
    )
    def post(self, request):
        org = _org(request)
        s = AssignmentSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        valid_from = d.get("valid_from") or timezone.now()
        valid_to = d.get("valid_to")
        if valid_to and valid_to <= valid_from:
            return _err("Valid-to must be after valid-from.")
        with tenant_context(request.tenant.id, org.id):
            with transaction.atomic():
                user = User.objects.filter(id=d["user_id"]).first()
                unit = OrganizationalUnit.objects.filter(id=d["unit_id"], organization=org).first()
                if user is None or unit is None:
                    return _err("User or unit not found.", "not_found", 404)
                if not OrganizationMembership.objects.filter(
                    tenant_id=org.tenant_id, organization=org, user=user, is_active=True
                ).exists():
                    return _err(
                        "User is not an active member of this organization.",
                        "user_not_in_organization",
                        400,
                    )
                try:
                    validate_assignment_overlap(
                        organization_id=org.id,
                        user_id=user.id,
                        unit_id=unit.id,
                        kind=d["kind"],
                        valid_from=valid_from,
                        valid_to=valid_to,
                        is_primary=d["is_primary"],
                    )
                except ValueError as exc:
                    return _err(str(exc))
                a = UnitAssignment(
                    tenant_id=org.tenant_id,
                    organization=org,
                    user=user,
                    unit=unit,
                    kind=d["kind"],
                    is_primary=d["is_primary"],
                    valid_from=valid_from,
                    valid_to=valid_to,
                    assigned_by=request.user,
                    reason=d.get("reason", ""),
                )
                if (err := _clean(a)) is not None:
                    return err
                a.save()
                payload = serialize_assignment(a)
                _audit(
                    request,
                    "organization.unit_assignment.created",
                    "unit_assignment",
                    a.id,
                    after=payload,
                )
                _event(request, "organization.unit_assignment.created", a.id, payload)
        return Response(payload, status=status.HTTP_201_CREATED)


class AssignmentEndSerializer(serializers.Serializer):
    effective_to = serializers.DateTimeField(required=False, allow_null=True)


class AssignmentEndView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_UNIT_ASSIGNMENT_MANAGE

    @extend_schema(
        tags=["organization-structure"],
        request=AssignmentEndSerializer,
        responses={200: AssignmentOutSerializer},
    )
    def post(self, request, assignment_id):
        org = _org(request)
        s = AssignmentEndSerializer(data=request.data or {})
        s.is_valid(raise_exception=True)
        end = s.validated_data.get("effective_to") or timezone.now()
        with tenant_context(request.tenant.id, org.id):
            with transaction.atomic():
                a = (
                    UnitAssignment.objects.select_for_update()
                    .filter(id=assignment_id, organization=org)
                    .first()
                )
                if a is None:
                    return _err("Assignment not found.", "not_found", 404)
                if a.status == UnitAssignment.Status.REVOKED:
                    return _err("Assignment already revoked.")
                if a.valid_to is not None:
                    return _err("Assignment has already been ended.")
                if end <= a.valid_from:
                    return _err("End must be after the assignment start.")
                before = serialize_assignment(a)
                a.valid_to = end
                a.save(update_fields=["valid_to", "updated_at"])
                payload = serialize_assignment(a)
                _audit(
                    request,
                    "organization.unit_assignment.ended",
                    "unit_assignment",
                    a.id,
                    before=before,
                    after=payload,
                )
                _event(request, "organization.unit_assignment.ended", a.id, payload)
        return Response(payload)


class OrganizationMembersView(APIView):
    """Active organization members for assignment/reporting pickers (D1.7).

    Read-only directory data behind the structure-read permission; it
    grants nothing by itself.
    """

    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_STRUCTURE_READ

    @extend_schema(tags=["organization-structure"], responses={200: MemberSchema(many=True)})
    def get(self, request):
        org = _org(request)
        with tenant_context(request.tenant.id, org.id):
            members = (
                OrganizationMembership.objects.filter(
                    tenant_id=org.tenant_id, organization=org, is_active=True
                )
                .select_related("user")
                .order_by("user__email")
            )
            return Response(
                [
                    {
                        "id": str(m.user_id),
                        "membership_id": (
                            str(tm_id)
                            if (
                                tm_id := TenantMembership.objects.filter(
                                    tenant_id=org.tenant_id, user_id=m.user_id, is_active=True
                                )
                                .values_list("id", flat=True)
                                .first()
                            )
                            else None
                        ),
                        "email": m.user.email,
                        "full_name": m.user.full_name,
                    }
                    for m in members
                ]
            )


def serialize_reporting(r):
    return {
        "id": str(r.id),
        "user_id": str(r.user_id),
        "user_email": r.user.email,
        "manager_id": str(r.manager_id),
        "manager_email": r.manager.email,
        "unit_id": str(r.unit_id) if r.unit_id else None,
        "line_type": r.line_type,
        "valid_from": r.valid_from.isoformat(),
        "valid_to": r.valid_to.isoformat() if r.valid_to else None,
        "status": r.status,
    }


class ReportingSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    manager_id = serializers.UUIDField()
    unit_id = serializers.UUIDField(required=False, allow_null=True)
    line_type = serializers.ChoiceField(
        choices=[c[0] for c in ReportingLine.LineType.choices], required=False, default="solid"
    )
    valid_from = serializers.DateTimeField(required=False, allow_null=True)
    valid_to = serializers.DateTimeField(required=False, allow_null=True)


class ReportingListCreateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_UNIT_ASSIGNMENT_MANAGE
            if request.method == "POST"
            else ACTION_UNIT_ASSIGNMENT_READ
        )
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["organization-structure"], responses={200: ReportingOutSerializer(many=True)}
    )
    def get(self, request):
        org = _org(request)
        with tenant_context(request.tenant.id, org.id):
            rows = (
                ReportingLine.objects.filter(organization=org)
                .select_related("user", "manager")
                .order_by("-valid_from")
            )
            return Response([serialize_reporting(r) for r in rows])

    @extend_schema(
        tags=["organization-structure"],
        request=ReportingSerializer,
        responses={201: ReportingOutSerializer},
    )
    def post(self, request):
        org = _org(request)
        s = ReportingSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        valid_from = d.get("valid_from") or timezone.now()
        valid_to = d.get("valid_to")
        if valid_to and valid_to <= valid_from:
            return _err("Valid-to must be after valid-from.")
        if d["user_id"] == d["manager_id"]:
            return _err("A user cannot report to themselves.")
        with tenant_context(request.tenant.id, org.id):
            with transaction.atomic():
                user = User.objects.filter(id=d["user_id"]).first()
                manager = User.objects.filter(id=d["manager_id"]).first()
                unit = None
                if d.get("unit_id"):
                    unit = OrganizationalUnit.objects.filter(
                        id=d["unit_id"], organization=org
                    ).first()
                    if unit is None:
                        return _err("Unit not found.", "not_found", 404)
                if user is None or manager is None:
                    return _err("User not found.", "not_found", 404)
                for target in (user, manager):
                    if not OrganizationMembership.objects.filter(
                        tenant_id=org.tenant_id, organization=org, user=target, is_active=True
                    ).exists():
                        return _err(
                            "Both users must be active members of this organization.",
                            "user_not_in_organization",
                            400,
                        )
                try:
                    validate_reporting_overlap(
                        organization_id=org.id,
                        user_id=user.id,
                        manager_id=manager.id,
                        unit_id=unit.id if unit else None,
                        line_type=d["line_type"],
                        valid_from=valid_from,
                        valid_to=valid_to,
                    )
                except ValueError as exc:
                    return _err(str(exc))
                r = ReportingLine(
                    tenant_id=org.tenant_id,
                    organization=org,
                    user=user,
                    manager=manager,
                    unit=unit,
                    line_type=d["line_type"],
                    valid_from=valid_from,
                    valid_to=valid_to,
                    created_by=request.user,
                )
                if (err := _clean(r)) is not None:
                    return err
                r.save()
                payload = serialize_reporting(r)
                _audit(
                    request,
                    "organization.reporting_line.created",
                    "reporting_line",
                    r.id,
                    after=payload,
                )
                _event(
                    request,
                    "organization.reporting_line.created",
                    r.id,
                    payload,
                    aggregate_type="reporting_line",
                )
        return Response(payload, status=status.HTTP_201_CREATED)
