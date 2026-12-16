"""D1 organisational structure APIs: unit types, units, tree, moves, relationships."""

from __future__ import annotations

from datetime import UTC, datetime, time

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.permissions import (
    ACTION_STRUCTURE_MANAGE,
    ACTION_STRUCTURE_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.events.service import enqueue_event
from platform_core.organizations.models import OrganizationalUnit, UnitRelationship, UnitType
from platform_core.organizations.structure_service import (
    LARGE_SUBTREE_THRESHOLD,
    create_unit,
    ensure_root_unit,
    move_unit,
    subtree_size,
    tree_as_at,
    validate_relationship_overlap,
)
from platform_core.tenants.context import tenant_context


def _err(message, code="validation_error", http=400):
    return Response({"error": {"code": code, "message": message}}, status=http)


def _clean(instance):
    """Run model validation, returning a 400 response instead of raising."""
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


def _event(request, event_type, aggregate_id, payload, aggregate_type="organizational_unit"):
    enqueue_event(
        tenant=request.tenant,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        correlation_id=getattr(request, "correlation_id", ""),
    )


def serialize_unit(unit):
    placement = unit.placements.order_by("-valid_from").first()
    return {
        "id": str(unit.id),
        "code": unit.code,
        "name": unit.name,
        "unit_type": unit.unit_type.code,
        "status": unit.status,
        "sensitive_boundary": unit.sensitive_boundary,
        "version": unit.version,
        "organization_id": str(unit.organization_id),
        "parent_unit_id": str(placement.parent_unit_id)
        if placement and placement.parent_unit_id
        else None,
    }


class UnitTypeSchema(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()
    can_contain = serializers.BooleanField()
    is_cost_bearing = serializers.BooleanField()
    is_location = serializers.BooleanField()


class UnitTypeListView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_STRUCTURE_READ

    @extend_schema(tags=["organization-structure"], responses={200: UnitTypeSchema(many=True)})
    def get(self, request):
        types = [
            {
                "code": t.code,
                "label": t.label,
                "can_contain": t.can_contain,
                "is_cost_bearing": t.is_cost_bearing,
                "is_location": t.is_location,
            }
            for t in UnitType.objects.order_by("code")
        ]
        return Response(types)


class UnitCreateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=64)
    name = serializers.CharField(max_length=255)
    unit_type = serializers.CharField(max_length=64)
    parent_unit_id = serializers.UUIDField(required=False, allow_null=True)


class UnitListCreateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_STRUCTURE_MANAGE if request.method == "POST" else ACTION_STRUCTURE_READ
        )
        super().initial(request, *args, **kwargs)

    @extend_schema(tags=["organization-structure"], responses={200: UnitTypeSchema(many=True)})
    def get(self, request):
        org = _org(request)
        with tenant_context(request.tenant.id, org.id):
            ensure_root_unit(org, actor=request.user)
            units = (
                OrganizationalUnit.objects.filter(organization=org)
                .select_related("unit_type")
                .order_by("name")
            )
            return Response([serialize_unit(u) for u in units])

    @extend_schema(
        tags=["organization-structure"],
        request=UnitCreateSerializer,
        responses={201: UnitTypeSchema},
    )
    def post(self, request):
        org = _org(request)
        s = UnitCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        with tenant_context(request.tenant.id, org.id):
            with transaction.atomic():
                parent = None
                if d.get("parent_unit_id"):
                    parent = OrganizationalUnit.objects.filter(
                        id=d["parent_unit_id"], organization=org
                    ).first()
                    if parent is None:
                        return _err(
                            "Parent unit not found in this organization.", "parent_not_found", 404
                        )
                try:
                    unit = create_unit(
                        organization=org,
                        actor=request.user,
                        code=d["code"].strip(),
                        name=d["name"].strip(),
                        unit_type_code=d["unit_type"],
                        parent_unit=parent,
                    )
                except ValueError as exc:
                    return _err(str(exc))
                payload = serialize_unit(unit)
                _audit(
                    request,
                    "organization.unit.created",
                    "organizational_unit",
                    unit.id,
                    after=payload,
                )
                _event(request, "organization.unit.created", unit.id, payload)
        return Response(payload, status=status.HTTP_201_CREATED)


class UnitPatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False)
    status = serializers.ChoiceField(
        choices=[c[0] for c in OrganizationalUnit.Status.choices], required=False
    )


class UnitDetailView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_STRUCTURE_MANAGE

    @extend_schema(
        tags=["organization-structure"],
        request=UnitPatchSerializer,
        responses={200: UnitTypeSchema},
    )
    def patch(self, request, unit_id):
        org = _org(request)
        s = UnitPatchSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        with tenant_context(request.tenant.id, org.id):
            with transaction.atomic():
                unit = (
                    OrganizationalUnit.objects.select_for_update()
                    .filter(id=unit_id, organization=org)
                    .first()
                )
                if unit is None:
                    return _err("Unit not found.", "not_found", 404)
                if (
                    s.validated_data.get("status") == OrganizationalUnit.Status.RETIRED
                    and unit.code == "ROOT"
                ):
                    return _err("The organisation root unit cannot be retired.")
                before = {f: getattr(unit, f) for f in s.validated_data}
                changed = {f: v for f, v in s.validated_data.items() if getattr(unit, f) != v}
                if not changed:
                    # No-op submission: no save, no audit, no outbox event.
                    return Response(serialize_unit(unit))
                for f, v in s.validated_data.items():
                    setattr(unit, f, v)
                if (err := _clean(unit)) is not None:
                    return err
                unit.save()
                payload = serialize_unit(unit)
                _audit(
                    request,
                    "organization.unit.updated",
                    "organizational_unit",
                    unit.id,
                    before=before,
                    after=payload,
                )
                _event(request, "organization.unit.updated", unit.id, payload)
        return Response(payload)


class MoveSerializer(serializers.Serializer):
    parent_unit_id = serializers.UUIDField(allow_null=True)
    effective_at = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class UnitMoveView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_STRUCTURE_MANAGE

    @extend_schema(
        tags=["organization-structure"], request=MoveSerializer, responses={200: UnitTypeSchema}
    )
    def post(self, request, unit_id):
        org = _org(request)
        s = MoveSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        with tenant_context(request.tenant.id, org.id):
            with transaction.atomic():
                unit = OrganizationalUnit.objects.filter(id=unit_id, organization=org).first()
                if unit is None:
                    return _err("Unit not found.", "not_found", 404)
                parent = None
                if d["parent_unit_id"]:
                    parent = OrganizationalUnit.objects.filter(
                        id=d["parent_unit_id"], organization=org
                    ).first()
                    if parent is None:
                        return _err(
                            "Parent unit not found in this organization.", "parent_not_found", 404
                        )
                effective_at = d.get("effective_at") or timezone.now()
                size = subtree_size(unit, org, effective_at)
                if size > LARGE_SUBTREE_THRESHOLD and not (d.get("reason") or "").strip():
                    return _err(
                        "A reason is required to move a large subtree (Tier-2).", "reason_required"
                    )
                try:
                    placement = move_unit(
                        organization=org,
                        actor=request.user,
                        unit=unit,
                        parent_unit=parent,
                        effective_at=effective_at,
                        reason=d.get("reason", ""),
                    )
                except ValueError as exc:
                    return _err(str(exc))
                payload = {
                    **serialize_unit(unit),
                    "valid_from": placement.valid_from.isoformat(),
                    "subtree_size": size,
                }
                _audit(
                    request,
                    "organization.unit.moved",
                    "organizational_unit",
                    unit.id,
                    after=payload,
                )
                _event(request, "organization.unit.moved", unit.id, payload)
        return Response(payload)


class TreeView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]
    required_action = ACTION_STRUCTURE_READ

    @extend_schema(tags=["organization-structure"], responses={200: UnitTypeSchema(many=True)})
    def get(self, request):
        org = _org(request)
        at_raw = request.query_params.get("at_date")
        at = None
        if at_raw:
            parsed = parse_datetime(at_raw)
            if parsed is None:
                try:
                    dt = datetime.combine(datetime.strptime(at_raw, "%Y-%m-%d").date(), time.min)
                    parsed = dt.replace(tzinfo=UTC)
                except ValueError:
                    return _err("at_date must be ISO date or datetime.", "invalid_at_date")
            at = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        with tenant_context(request.tenant.id, org.id):
            ensure_root_unit(org, actor=request.user)
            tree = tree_as_at(organization=org, at=at or timezone.now())
        return Response({"at": (at or timezone.now()).isoformat(), "tree": tree})


class RelationshipSerializer(serializers.Serializer):
    from_unit_id = serializers.UUIDField()
    to_unit_id = serializers.UUIDField()
    relationship_type = serializers.ChoiceField(
        choices=[c[0] for c in UnitRelationship.RelationshipType.choices]
    )
    valid_from = serializers.DateTimeField(required=False, allow_null=True)
    valid_to = serializers.DateTimeField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")


def serialize_relationship(r):
    return {
        "id": str(r.id),
        "from_unit_id": str(r.from_unit_id),
        "to_unit_id": str(r.to_unit_id),
        "relationship_type": r.relationship_type,
        "valid_from": r.valid_from.isoformat(),
        "valid_to": r.valid_to.isoformat() if r.valid_to else None,
        "note": r.note,
    }


class RelationshipOutSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    from_unit_id = serializers.UUIDField()
    to_unit_id = serializers.UUIDField()
    relationship_type = serializers.CharField()
    valid_from = serializers.DateTimeField()
    valid_to = serializers.DateTimeField(allow_null=True)
    note = serializers.CharField()


class RelationshipListCreateView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_STRUCTURE_MANAGE if request.method == "POST" else ACTION_STRUCTURE_READ
        )
        super().initial(request, *args, **kwargs)

    @extend_schema(
        tags=["organization-structure"], responses={200: RelationshipOutSerializer(many=True)}
    )
    def get(self, request):
        org = _org(request)
        with tenant_context(request.tenant.id, org.id):
            rows = UnitRelationship.objects.filter(organization=org).order_by("-created_at")
            return Response([serialize_relationship(r) for r in rows])

    @extend_schema(
        tags=["organization-structure"],
        request=RelationshipSerializer,
        responses={201: RelationshipOutSerializer},
    )
    def post(self, request):
        org = _org(request)
        s = RelationshipSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        valid_from = d.get("valid_from") or timezone.now()
        valid_to = d.get("valid_to")
        if valid_to and valid_to <= valid_from:
            return _err("Valid-to must be after valid-from.")
        with tenant_context(request.tenant.id, org.id):
            with transaction.atomic():
                from_u = OrganizationalUnit.objects.filter(
                    id=d["from_unit_id"], organization=org
                ).first()
                to_u = OrganizationalUnit.objects.filter(
                    id=d["to_unit_id"], organization=org
                ).first()
                if from_u is None or to_u is None:
                    return _err("Units not found in this organization.", "not_found", 404)
                try:
                    validate_relationship_overlap(
                        organization_id=org.id,
                        from_unit_id=from_u.id,
                        to_unit_id=to_u.id,
                        relationship_type=d["relationship_type"],
                        valid_from=valid_from,
                        valid_to=valid_to,
                    )
                except ValueError as exc:
                    return _err(str(exc))
                rel = UnitRelationship(
                    tenant_id=org.tenant_id,
                    organization=org,
                    from_unit=from_u,
                    to_unit=to_u,
                    relationship_type=d["relationship_type"],
                    valid_from=valid_from,
                    valid_to=valid_to,
                    note=d.get("note", ""),
                    created_by=request.user,
                )
                if (err := _clean(rel)) is not None:
                    return err
                rel.save()
                payload = serialize_relationship(rel)
                _audit(
                    request,
                    "organization.unit_relationship.created",
                    "unit_relationship",
                    rel.id,
                    after=payload,
                )
                _event(
                    request,
                    "organization.unit_relationship.created",
                    rel.id,
                    payload,
                    aggregate_type="unit_relationship",
                )
        return Response(payload, status=status.HTTP_201_CREATED)
