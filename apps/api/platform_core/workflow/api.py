"""Organisation-scoped workflow definition APIs (D4.4, ADR-032/034)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.governance import (
    propose_change,
    serialize_change,
)
from platform_core.authorization.models import GovernanceChange
from platform_core.authorization.permissions import (
    ACTION_WORKFLOW_DEFINITION_MANAGE,
    ACTION_WORKFLOW_DEFINITION_READ,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.events.service import enqueue_event
from platform_core.tenants.context import tenant_context
from platform_core.workflow.governance import (
    WorkflowGovernanceError,
    retire_workflow_version,
)
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion
from platform_core.workflow.simulation import (
    RequesterContext,
    SimulationInput,
    TransactionContext,
    simulate_workflow,
)
from platform_core.workflow.validation import validate_configuration


def _error(code, message, http_status=status.HTTP_400_BAD_REQUEST, details=None):
    body = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return Response(body, status=http_status)


def _definition_data(definition: WorkflowDefinition) -> dict:
    active = definition.versions.filter(status=WorkflowVersion.Status.ACTIVE).first()
    latest = definition.versions.order_by("-sequence").first()
    return {
        "id": str(definition.id),
        "organization_id": str(definition.organization_id),
        "code": definition.code,
        "domain": definition.domain,
        "transaction_type": definition.transaction_type,
        "name": definition.name,
        "description": definition.description,
        "status": definition.status,
        "version": definition.version,
        "active_version": _version_data(active) if active else None,
        "latest_version": _version_data(latest) if latest else None,
        "created_at": definition.created_at.isoformat(),
        "updated_at": definition.updated_at.isoformat(),
    }


def _version_data(version: WorkflowVersion) -> dict:
    return {
        "id": str(version.id),
        "definition_id": str(version.definition_id),
        "organization_id": str(version.organization_id),
        "sequence": version.sequence,
        "configuration": version.configuration,
        "schema_version": version.schema_version,
        "status": version.status,
        "version": version.version,
        "published_by_id": str(version.published_by_id) if version.published_by_id else None,
        "published_at": version.published_at.isoformat() if version.published_at else None,
        "activated_by_id": str(version.activated_by_id) if version.activated_by_id else None,
        "activated_at": version.activated_at.isoformat() if version.activated_at else None,
        "retired_by_id": str(version.retired_by_id) if version.retired_by_id else None,
        "retired_at": version.retired_at.isoformat() if version.retired_at else None,
        "created_at": version.created_at.isoformat(),
        "updated_at": version.updated_at.isoformat(),
    }


def _audit(request, action, target_type, target_id, before, after, event_type):
    record_audit_event(
        tenant=request.tenant,
        actor=request.user,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before=before,
        after=after,
        correlation_id=getattr(request, "correlation_id", ""),
        source="workflow",
    )
    enqueue_event(
        tenant=request.tenant,
        event_type=event_type,
        aggregate_type=target_type,
        aggregate_id=target_id,
        payload=after or {},
        correlation_id=getattr(request, "correlation_id", ""),
    )


def _organization(request):
    organization = getattr(request, "organization", None)
    if organization is None:
        return None, _error(
            "organization_context_required",
            "Select an organisation before managing workflow definitions.",
            status.HTTP_400_BAD_REQUEST,
        )
    return organization, None


class WorkflowView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_WORKFLOW_DEFINITION_READ
            if request.method in {"GET", "HEAD", "OPTIONS"}
            else ACTION_WORKFLOW_DEFINITION_MANAGE
        )
        self.direct_authorization_only = request.method not in {"GET", "HEAD", "OPTIONS"}
        super().initial(request, *args, **kwargs)


class DefinitionCreateSerializer(serializers.Serializer):
    code = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", max_length=64)
    domain = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", max_length=64)
    transaction_type = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", max_length=64)
    name = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, default="")


class DefinitionUpdateSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=255, required=False)
    description = serializers.CharField(required=False, allow_blank=True)


class NewVersionSerializer(serializers.Serializer):
    expected_definition_version = serializers.IntegerField(min_value=1)


class VersionUpdateSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)
    configuration = serializers.JSONField()


class ExpectedVersionSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)


class RetireVersionSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)
    reason = serializers.CharField()

    def validate_reason(self, value):
        trimmed = value.strip()
        if not trimmed:
            raise serializers.ValidationError("A retirement reason is required.")
        return trimmed


class ExplicitTimezoneDateTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        parsed = parse_datetime(value) if isinstance(value, str) else None
        if parsed is None or timezone.is_naive(parsed):
            raise serializers.ValidationError(
                "Datetime must be an ISO value with an explicit timezone offset."
            )
        return super().to_internal_value(value)


class SimulationRequestSerializer(serializers.Serializer):
    requester_user_id = serializers.UUIDField()
    as_of = ExplicitTimezoneDateTimeField()
    transaction = serializers.DictField()
    decisions = serializers.DictField(required=False, default=dict)
    resubmission_attempts = serializers.DictField(required=False, default=dict)

    def validate_transaction(self, value):
        allowed = {"amount", "category", "project", "site", "department", "cost_centre", "unit_id"}
        unknown = set(value) - allowed
        if unknown:
            raise serializers.ValidationError(
                f"Unsupported transaction attributes: {', '.join(sorted(unknown))}."
            )
        if "amount" in value and value["amount"] is not None:
            try:
                value["amount"] = Decimal(str(value["amount"]))
            except Exception as exc:
                raise serializers.ValidationError("amount must be a decimal value.") from exc
            if not value["amount"].is_finite():
                raise serializers.ValidationError("amount must be a finite decimal value.")
        if value.get("unit_id"):
            try:
                value["unit_id"] = UUID(str(value["unit_id"]))
            except (ValueError, TypeError) as exc:
                raise serializers.ValidationError("unit_id must be a UUID.") from exc
        return value

    def validate_decisions(self, value):
        if len(value) > 100:
            raise serializers.ValidationError("At most 100 approval groups may be supplied.")
        normalized_groups = {}
        for group_id, group_decisions in value.items():
            if not isinstance(group_id, str) or not isinstance(group_decisions, dict):
                raise serializers.ValidationError(
                    "Each decision group must map a group identifier to approver decisions."
                )
            if len(group_decisions) > 100:
                raise serializers.ValidationError(
                    "At most 100 approver decisions are allowed per group."
                )
            normalized_decisions = {}
            for approver_id, decision in group_decisions.items():
                try:
                    canonical_id = str(UUID(str(approver_id)))
                except (ValueError, TypeError, AttributeError) as exc:
                    raise serializers.ValidationError(
                        "Approver decision keys must be user UUIDs."
                    ) from exc
                if canonical_id in normalized_decisions:
                    raise serializers.ValidationError(
                        "Approver decision keys must not duplicate the same user UUID."
                    )
                if not isinstance(decision, str) or decision not in {
                    "approve",
                    "reject",
                    "abstain",
                }:
                    raise serializers.ValidationError(
                        "Decisions must be approve, reject or abstain."
                    )
                normalized_decisions[canonical_id] = decision
            normalized_groups[group_id] = normalized_decisions
        return normalized_groups

    def validate_resubmission_attempts(self, value):
        if len(value) > 50:
            raise serializers.ValidationError("At most 50 resubmission counters are allowed.")
        for stage_id, attempts in value.items():
            if (
                not isinstance(stage_id, str)
                or isinstance(attempts, bool)
                or not isinstance(attempts, int)
                or attempts < 0
            ):
                raise serializers.ValidationError(
                    "Resubmission counters must map stage identifiers to non-negative integers."
                )
        return value


class GovernanceProposalSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)
    expected_definition_version = serializers.IntegerField(min_value=1)
    effective_at = ExplicitTimezoneDateTimeField()
    reason = serializers.CharField()
    simulation = SimulationRequestSerializer()

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("A reason is required.")
        return value.strip()


class DefinitionListCreateView(WorkflowView):
    @extend_schema(
        tags=["workflows"], responses=OpenApiTypes.OBJECT, operation_id="workflow_definition_list"
    )
    def get(self, request):
        organization, error = _organization(request)
        if error:
            return error
        with tenant_context(request.tenant.id, organization.id):
            definitions = WorkflowDefinition.objects.filter(
                tenant=request.tenant, organization=organization
            ).order_by("code")
            return Response({"results": [_definition_data(item) for item in definitions]})

    @extend_schema(
        tags=["workflows"],
        request=DefinitionCreateSerializer,
        responses={201: OpenApiTypes.OBJECT},
        operation_id="workflow_definition_create",
    )
    def post(self, request):
        organization, error = _organization(request)
        if error:
            return error
        serializer = DefinitionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with tenant_context(request.tenant.id, organization.id), transaction.atomic():
            if WorkflowDefinition.objects.filter(
                tenant=request.tenant,
                organization=organization,
                code=data["code"],
            ).exists():
                return _error(
                    "duplicate_code",
                    "A workflow definition with this code already exists in this organisation.",
                    409,
                )
            try:
                with transaction.atomic():
                    definition = WorkflowDefinition.objects.create(
                        tenant=request.tenant,
                        organization=organization,
                        **data,
                    )
            except IntegrityError:
                return _error(
                    "duplicate_code",
                    "A workflow definition with this code already exists in this organisation.",
                    409,
                )
            WorkflowVersion.objects.create(
                tenant=request.tenant,
                organization=organization,
                definition=definition,
                sequence=1,
                configuration={},
            )
            result = _definition_data(definition)
            _audit(
                request,
                "workflow.definition.created",
                "workflow_definition",
                definition.id,
                None,
                result,
                "workflow.definition.created",
            )
        return Response(result, status=status.HTTP_201_CREATED)


class DefinitionDetailView(WorkflowView):
    @extend_schema(
        tags=["workflows"], responses=OpenApiTypes.OBJECT, operation_id="workflow_definition_detail"
    )
    def get(self, request, definition_id):
        organization, error = _organization(request)
        if error:
            return error
        with tenant_context(request.tenant.id, organization.id):
            definition = WorkflowDefinition.objects.filter(
                id=definition_id, tenant=request.tenant, organization=organization
            ).first()
            if definition is None:
                return _error("not_found", "Workflow definition was not found.", 404)
            return Response(_definition_data(definition))

    @extend_schema(
        tags=["workflows"],
        request=DefinitionUpdateSerializer,
        responses=OpenApiTypes.OBJECT,
        operation_id="workflow_definition_update",
    )
    def patch(self, request, definition_id):
        organization, error = _organization(request)
        if error:
            return error
        serializer = DefinitionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with tenant_context(request.tenant.id, organization.id), transaction.atomic():
            definition = (
                WorkflowDefinition.objects.select_for_update()
                .filter(id=definition_id, tenant=request.tenant, organization=organization)
                .first()
            )
            if definition is None:
                return _error("not_found", "Workflow definition was not found.", 404)
            if definition.version != data["expected_version"]:
                return _error("version_conflict", "Workflow definition changed; reload it.", 409)
            before = _definition_data(definition)
            for field in ("name", "description"):
                if field in data:
                    setattr(definition, field, data[field])
            definition.version += 1
            definition.save(update_fields=["name", "description", "version", "updated_at"])
            result = _definition_data(definition)
            _audit(
                request,
                "workflow.definition.updated",
                "workflow_definition",
                definition.id,
                before,
                result,
                "workflow.definition.updated",
            )
        return Response(result)


class VersionListCreateView(WorkflowView):
    @extend_schema(
        tags=["workflows"], responses=OpenApiTypes.OBJECT, operation_id="workflow_version_list"
    )
    def get(self, request, definition_id):
        organization, error = _organization(request)
        if error:
            return error
        with tenant_context(request.tenant.id, organization.id):
            definition = WorkflowDefinition.objects.filter(
                id=definition_id, tenant=request.tenant, organization=organization
            ).first()
            if definition is None:
                return _error("not_found", "Workflow definition was not found.", 404)
            versions = definition.versions.order_by("-sequence")
            return Response({"results": [_version_data(item) for item in versions]})

    @extend_schema(
        tags=["workflows"],
        request=NewVersionSerializer,
        responses={201: OpenApiTypes.OBJECT},
        operation_id="workflow_version_create",
    )
    def post(self, request, definition_id):
        organization, error = _organization(request)
        if error:
            return error
        serializer = NewVersionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with tenant_context(request.tenant.id, organization.id), transaction.atomic():
            definition = (
                WorkflowDefinition.objects.select_for_update()
                .filter(id=definition_id, tenant=request.tenant, organization=organization)
                .first()
            )
            if definition is None:
                return _error("not_found", "Workflow definition was not found.", 404)
            if definition.version != serializer.validated_data["expected_definition_version"]:
                return _error("version_conflict", "Workflow definition changed; reload it.", 409)
            if definition.versions.filter(
                status__in=[WorkflowVersion.Status.DRAFT, WorkflowVersion.Status.VALIDATED]
            ).exists():
                return _error(
                    "draft_exists",
                    "Retire or finish the existing draft before creating another.",
                    409,
                )
            source = (
                definition.versions.filter(status=WorkflowVersion.Status.ACTIVE).first()
                or definition.versions.filter(status=WorkflowVersion.Status.PUBLISHED)
                .order_by("-sequence")
                .first()
                or definition.versions.order_by("-sequence").first()
            )
            sequence = (definition.versions.aggregate(value=Max("sequence"))["value"] or 0) + 1
            version = WorkflowVersion.objects.create(
                tenant=request.tenant,
                organization=organization,
                definition=definition,
                sequence=sequence,
                configuration=source.configuration if source else {},
            )
            definition.version += 1
            definition.save(update_fields=["version", "updated_at"])
            result = _version_data(version)
            _audit(
                request,
                "workflow.version.draft_created",
                "workflow_version",
                version.id,
                None,
                result,
                "workflow.version.draft_created",
            )
        return Response(result, status=status.HTTP_201_CREATED)


class VersionDetailView(WorkflowView):
    @extend_schema(
        tags=["workflows"], responses=OpenApiTypes.OBJECT, operation_id="workflow_version_detail"
    )
    def get(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        with tenant_context(request.tenant.id, organization.id):
            version = WorkflowVersion.objects.filter(
                id=version_id, tenant=request.tenant, organization=organization
            ).first()
            if version is None:
                return _error("not_found", "Workflow version was not found.", 404)
            return Response(_version_data(version))

    @extend_schema(
        tags=["workflows"],
        request=VersionUpdateSerializer,
        responses=OpenApiTypes.OBJECT,
        operation_id="workflow_version_update",
    )
    def patch(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        serializer = VersionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with tenant_context(request.tenant.id, organization.id), transaction.atomic():
            version = (
                WorkflowVersion.objects.select_for_update()
                .filter(id=version_id, tenant=request.tenant, organization=organization)
                .first()
            )
            if version is None:
                return _error("not_found", "Workflow version was not found.", 404)
            if version.version != data["expected_version"]:
                return _error("version_conflict", "Workflow version changed; reload it.", 409)
            if version.status not in {
                WorkflowVersion.Status.DRAFT,
                WorkflowVersion.Status.VALIDATED,
            }:
                return _error("immutable_version", "Only drafts can be edited.", 409)
            before = _version_data(version)
            version.configuration = data["configuration"]
            version.status = WorkflowVersion.Status.DRAFT
            version.version += 1
            try:
                version.save(update_fields=["configuration", "status", "version", "updated_at"])
            except ValidationError as exc:
                return _error(
                    "validation_error", "Workflow configuration is invalid.", 400, exc.message_dict
                )
            result = _version_data(version)
            _audit(
                request,
                "workflow.version.draft_updated",
                "workflow_version",
                version.id,
                before,
                result,
                "workflow.version.draft_updated",
            )
        return Response(result)


class VersionValidateView(WorkflowView):
    @extend_schema(
        tags=["workflows"],
        request=ExpectedVersionSerializer,
        responses=OpenApiTypes.OBJECT,
        operation_id="workflow_version_validate",
    )
    def post(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        serializer = ExpectedVersionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with tenant_context(request.tenant.id, organization.id), transaction.atomic():
            version = (
                WorkflowVersion.objects.select_for_update()
                .filter(id=version_id, tenant=request.tenant, organization=organization)
                .first()
            )
            if version is None:
                return _error("not_found", "Workflow version was not found.", 404)
            if version.version != serializer.validated_data["expected_version"]:
                return _error("version_conflict", "Workflow version changed; reload it.", 409)
            if version.status not in {
                WorkflowVersion.Status.DRAFT,
                WorkflowVersion.Status.VALIDATED,
            }:
                return _error("invalid_state", "Only drafts can be validated.", 409)
            validation = validate_configuration(version.configuration)
            if not validation.valid:
                return _error(
                    "invalid_configuration",
                    "Workflow configuration did not pass validation.",
                    400,
                    [issue.as_dict() for issue in validation.issues],
                )
            before = _version_data(version)
            version.status = WorkflowVersion.Status.VALIDATED
            version.version += 1
            version.save(update_fields=["status", "version", "updated_at"])
            result = {**_version_data(version), "validation": {"valid": True, "issues": []}}
            _audit(
                request,
                "workflow.version.validated",
                "workflow_version",
                version.id,
                before,
                result,
                "workflow.version.validated",
            )
        return Response(result)


def _build_simulation_input(version, tenant, organization, data):
    transaction_data = data["transaction"]
    transaction_context = TransactionContext(
        amount=transaction_data.get("amount"),
        category=transaction_data.get("category"),
        project=transaction_data.get("project"),
        site=transaction_data.get("site"),
        department=transaction_data.get("department"),
        cost_centre=transaction_data.get("cost_centre"),
        unit_id=transaction_data.get("unit_id"),
    )
    return SimulationInput(
        tenant_id=tenant.id,
        organization_id=organization.id,
        definition_id=version.definition_id,
        version_id=version.id,
        version_sequence=version.sequence,
        configuration=version.configuration,
        schema_version=version.schema_version or 0,
        transaction=transaction_context,
        requester=RequesterContext(user_id=data["requester_user_id"]),
        as_of=data["as_of"],
        decisions=data.get("decisions") or {},
        resubmission_attempts=data.get("resubmission_attempts") or {},
    )


def _simulation_evidence(result, configuration, simulation_input):
    import hashlib
    import json

    data = result.as_dict()
    stages = []
    for stage in data.get("stages", []):
        groups = []
        for group in stage.get("groups", []):
            resolver = group.get("resolver_outcome") or {}
            groups.append(
                {
                    "id": group.get("id"),
                    "status": group.get("status"),
                    "resolver_status": resolver.get("status"),
                    "resolved_approver_count": len(resolver.get("approvers") or []),
                    "quorum": group.get("quorum"),
                    "decision_counts": group.get("decision_counts"),
                }
            )
        stages.append(
            {
                "id": stage.get("id"),
                "status": stage.get("status"),
                "condition_status": (stage.get("condition") or {}).get("status"),
                "groups": groups,
            }
        )
    canonical = json.dumps(configuration, sort_keys=True, separators=(",", ":"), default=str)
    decisions = [
        decision
        for group_decisions in simulation_input.decisions.values()
        for decision in group_decisions.values()
    ]
    input_evidence = {
        "as_of": simulation_input.as_of.isoformat(),
        "transaction": {
            "amount": str(simulation_input.transaction.amount)
            if simulation_input.transaction.amount is not None
            else None,
            "category": simulation_input.transaction.category,
            "project": simulation_input.transaction.project,
            "site": simulation_input.transaction.site,
            "department": simulation_input.transaction.department,
            "cost_centre": simulation_input.transaction.cost_centre,
            "unit_id": str(simulation_input.transaction.unit_id)
            if simulation_input.transaction.unit_id
            else None,
        },
        "decision_counts": {
            value: decisions.count(value) for value in ("approve", "reject", "abstain")
        },
        "resubmission_attempts": simulation_input.resubmission_attempts,
    }
    input_canonical = json.dumps(input_evidence, sort_keys=True, separators=(",", ":"), default=str)
    return {
        "status": data["status"],
        "route_outcome": data["route_outcome"],
        "schema_version": data["schema_version"],
        "as_of": data["as_of"],
        "configuration_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "input_sha256": hashlib.sha256(input_canonical.encode("utf-8")).hexdigest(),
        "stages": stages,
        "warnings": data.get("warnings", []),
        "errors": data.get("errors", []),
    }


class VersionSimulateView(WorkflowView):
    @extend_schema(
        tags=["workflows"],
        request=SimulationRequestSerializer,
        responses=OpenApiTypes.OBJECT,
        operation_id="workflow_version_simulate",
    )
    def post(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        serializer = SimulationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with tenant_context(request.tenant.id, organization.id):
            version = (
                WorkflowVersion.objects.select_related("definition")
                .filter(id=version_id, tenant=request.tenant, organization=organization)
                .first()
            )
            if version is None:
                return _error("not_found", "Workflow version was not found.", 404)
            if version.status == WorkflowVersion.Status.RETIRED:
                return _error("invalid_state", "Retired versions cannot be simulated.", 409)
            simulation_input = _build_simulation_input(
                version, request.tenant, organization, serializer.validated_data
            )
            result = simulate_workflow(simulation_input)
            return Response(result.as_dict())


class VersionGovernanceView(WorkflowView):
    change_type = None
    expected_status = None

    @extend_schema(
        tags=["workflows"],
        request=GovernanceProposalSerializer,
        responses={202: OpenApiTypes.OBJECT},
    )
    def post(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        serializer = GovernanceProposalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data["effective_at"] < timezone.now() - timedelta(seconds=30):
            return _error(
                "invalid_effective_date",
                "Effective date cannot be more than 30 seconds in the past.",
            )
        with tenant_context(request.tenant.id, organization.id), transaction.atomic():
            version_ref = (
                WorkflowVersion.objects.select_related("definition")
                .filter(id=version_id, tenant=request.tenant, organization=organization)
                .first()
            )
            if version_ref is None:
                return _error("not_found", "Workflow version was not found.", 404)
            definition = (
                WorkflowDefinition.objects.select_for_update()
                .filter(
                    pk=version_ref.definition_id,
                    tenant=request.tenant,
                    organization=organization,
                )
                .first()
            )
            if definition is None:
                return _error("not_found", "Workflow definition was not found.", 404)
            version = (
                WorkflowVersion.objects.select_for_update()
                .filter(
                    id=version_id,
                    tenant=request.tenant,
                    organization=organization,
                    definition=definition,
                )
                .first()
            )
            if version is None:
                return _error("not_found", "Workflow version was not found.", 404)
            if version.status != self.expected_status:
                return _error(
                    "invalid_state",
                    f"Workflow version must be {self.expected_status} before this action.",
                    409,
                )
            if (
                version.version != data["expected_version"]
                or definition.version != data["expected_definition_version"]
            ):
                return _error(
                    "version_conflict", "Workflow definition or version changed; reload it.", 409
                )

            simulation_input = _build_simulation_input(
                version, request.tenant, organization, data["simulation"]
            )
            simulation = simulate_workflow(simulation_input)
            if simulation.status != "completed" or simulation.route_outcome == "incomplete":
                return _error(
                    "simulation_required",
                    "A complete simulation without an incomplete route is required "
                    "before publication or activation.",
                    400,
                    simulation.as_dict(),
                )
            evidence = _simulation_evidence(simulation, version.configuration, simulation_input)
            active = definition.versions.filter(status=WorkflowVersion.Status.ACTIVE).first()
            before = {
                "version_id": str(version.id),
                "version_status": version.status,
                "version_version": version.version,
                "definition_version": definition.version,
                "active_version_id": str(active.id) if active else None,
            }
            after = {
                "version_id": str(version.id),
                "definition_id": str(definition.id),
                "organization_id": str(organization.id),
                "definition_version": definition.version,
                "active_version_id": str(active.id) if active else None,
                "simulation_evidence": evidence,
            }
            change = propose_change(
                tenant=request.tenant,
                organization=organization,
                change_type=self.change_type,
                target_type="workflow_version",
                target_id=version.id,
                before=before,
                after=after,
                reason=data["reason"],
                maker=request.user,
                effective_at=data["effective_at"],
                expected_version=version.version,
            )
            result = serialize_change(change)
            record_audit_event(
                tenant=request.tenant,
                actor=request.user,
                action="workflow.governance.proposed",
                target_type="governance_change",
                target_id=change.id,
                after=result,
                correlation_id=getattr(request, "correlation_id", ""),
                source="workflow_governance",
            )
            enqueue_event(
                tenant=request.tenant,
                event_type="workflow.governance.proposed",
                aggregate_type="governance_change",
                aggregate_id=change.id,
                payload=result,
                correlation_id=getattr(request, "correlation_id", ""),
            )
        return Response(result, status=status.HTTP_202_ACCEPTED)


class VersionPublishView(VersionGovernanceView):
    change_type = GovernanceChange.ChangeType.WORKFLOW_PUBLISH
    expected_status = WorkflowVersion.Status.VALIDATED

    @extend_schema(
        tags=["workflows"],
        request=GovernanceProposalSerializer,
        responses={202: OpenApiTypes.OBJECT},
        operation_id="workflow_version_publish",
    )
    def post(self, request, version_id):
        return super().post(request, version_id)


class VersionActivateView(VersionGovernanceView):
    change_type = GovernanceChange.ChangeType.WORKFLOW_ACTIVATE
    expected_status = WorkflowVersion.Status.PUBLISHED

    @extend_schema(
        tags=["workflows"],
        request=GovernanceProposalSerializer,
        responses={202: OpenApiTypes.OBJECT},
        operation_id="workflow_version_activate",
    )
    def post(self, request, version_id):
        return super().post(request, version_id)


class VersionRetireView(WorkflowView):
    @extend_schema(
        tags=["workflows"],
        request=RetireVersionSerializer,
        responses=OpenApiTypes.OBJECT,
        operation_id="workflow_version_retire",
    )
    def post(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        serializer = RetireVersionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            with tenant_context(request.tenant.id, organization.id):
                result = retire_workflow_version(
                    version_id=version_id,
                    tenant=request.tenant,
                    organization=organization,
                    actor=request.user,
                    expected_version=data["expected_version"],
                    reason=data["reason"],
                    correlation_id=getattr(request, "correlation_id", ""),
                )
        except WorkflowGovernanceError as exc:
            return _error(exc.code, exc.message, exc.status)
        return Response(result)


class VersionWithdrawView(VersionRetireView):
    """Explicit Tier-1 withdrawal endpoint for the currently active version."""

    @extend_schema(
        tags=["workflows"],
        request=RetireVersionSerializer,
        responses=OpenApiTypes.OBJECT,
        operation_id="workflow_version_withdraw",
    )
    def post(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        with tenant_context(request.tenant.id, organization.id):
            version = WorkflowVersion.objects.filter(
                id=version_id, tenant=request.tenant, organization=organization
            ).first()
            if version is None:
                return _error("not_found", "Workflow version was not found.", 404)
            if version.status != WorkflowVersion.Status.ACTIVE:
                return _error(
                    "invalid_state", "Only the active workflow version can be withdrawn.", 409
                )
        return super().post(request, version_id)


class VersionHistoryView(WorkflowView):
    @extend_schema(
        tags=["workflows"], responses=OpenApiTypes.OBJECT, operation_id="workflow_version_history"
    )
    def get(self, request, version_id):
        organization, error = _organization(request)
        if error:
            return error
        with tenant_context(request.tenant.id, organization.id):
            version = WorkflowVersion.objects.filter(
                id=version_id, tenant=request.tenant, organization=organization
            ).first()
            if version is None:
                return _error("not_found", "Workflow version was not found.", 404)
            changes = GovernanceChange.objects.filter(
                tenant=request.tenant,
                organization=organization,
                target_type="workflow_version",
                target_id=str(version.id),
            ).order_by("-created_at")
            return Response(
                {
                    "version": _version_data(version),
                    "governance_changes": [serialize_change(item) for item in changes],
                }
            )
