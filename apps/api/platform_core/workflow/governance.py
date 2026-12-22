"""Tier-2 workflow publication/activation and Tier-1 retirement (D4.4)."""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from platform_core.audit.service import record_audit_event
from platform_core.events.service import enqueue_event
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion
from platform_core.workflow.validation import validate_configuration


class WorkflowGovernanceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _snapshot(version: WorkflowVersion) -> dict:
    return {
        "id": str(version.id),
        "definition_id": str(version.definition_id),
        "organization_id": str(version.organization_id),
        "sequence": version.sequence,
        "status": version.status,
        "version": version.version,
        "published_at": version.published_at.isoformat() if version.published_at else None,
        "activated_at": version.activated_at.isoformat() if version.activated_at else None,
        "retired_at": version.retired_at.isoformat() if version.retired_at else None,
    }


def apply_workflow_governance_change(*, change, actor) -> dict:
    """Apply an approved D4 publication or activation under row locks.

    The caller owns the surrounding GovernanceChange transaction. Definition
    locking serializes activation proposals for the same definition; the
    partial unique index remains the final database-level invariant.
    """
    now = timezone.now()
    if change.effective_at is None or change.effective_at > now:
        raise WorkflowGovernanceError(
            "not_yet_effective", "Workflow governance change is not yet effective.", 409
        )

    after = change.after or {}
    definition_id = after.get("definition_id")
    with transaction.atomic():
        definition = (
            WorkflowDefinition.objects.select_for_update()
            .filter(
                id=definition_id,
                tenant=change.tenant,
                organization=change.organization,
            )
            .first()
        )
        if definition is None:
            raise WorkflowGovernanceError("not_found", "Workflow definition was not found.", 404)

        version = (
            WorkflowVersion.objects.select_for_update()
            .filter(
                id=change.target_id,
                tenant=change.tenant,
                organization=change.organization,
                definition=definition,
            )
            .first()
        )
        if version is None:
            raise WorkflowGovernanceError("not_found", "Workflow version was not found.", 404)
        if change.expected_version is None or version.version != change.expected_version:
            raise WorkflowGovernanceError(
                "version_conflict", "Workflow version changed after the proposal.", 409
            )
        expected_definition_version = after.get("definition_version")
        if expected_definition_version is None or definition.version != expected_definition_version:
            raise WorkflowGovernanceError(
                "version_conflict", "Workflow definition changed after the proposal.", 409
            )

        before = _snapshot(version)
        if change.change_type == "workflow_publish":
            if version.status != WorkflowVersion.Status.VALIDATED:
                raise WorkflowGovernanceError(
                    "invalid_state", "Only a validated workflow version can be published.", 409
                )
            validation = validate_configuration(version.configuration)
            if not validation.valid:
                raise WorkflowGovernanceError(
                    "invalid_configuration",
                    "Workflow configuration is no longer valid; validate it again.",
                    409,
                )
            version.status = WorkflowVersion.Status.PUBLISHED
            version.published_by = actor
            version.published_at = now
            version.version += 1
            try:
                version.save(
                    update_fields=[
                        "status",
                        "published_by",
                        "published_at",
                        "version",
                        "updated_at",
                    ]
                )
            except ValidationError as exc:
                raise WorkflowGovernanceError("invalid_transition", str(exc), 409) from exc
            action = "published"
        elif change.change_type == "workflow_activate":
            if version.status != WorkflowVersion.Status.PUBLISHED:
                raise WorkflowGovernanceError(
                    "invalid_state", "Only a published workflow version can be activated.", 409
                )
            active = (
                WorkflowVersion.objects.select_for_update()
                .filter(definition=definition, status=WorkflowVersion.Status.ACTIVE)
                .first()
            )
            expected_active_id = after.get("active_version_id")
            if (str(active.id) if active else None) != expected_active_id:
                raise WorkflowGovernanceError(
                    "version_conflict",
                    "The active workflow version changed after the proposal.",
                    409,
                )
            if active is not None:
                active.status = WorkflowVersion.Status.RETIRED
                active.retired_by = actor
                active.retired_at = now
                active.version += 1
                try:
                    active.save(
                        update_fields=[
                            "status",
                            "retired_by",
                            "retired_at",
                            "version",
                            "updated_at",
                        ]
                    )
                except ValidationError as exc:
                    raise WorkflowGovernanceError("invalid_transition", str(exc), 409) from exc

            version.status = WorkflowVersion.Status.ACTIVE
            version.activated_by = actor
            version.activated_at = now
            version.version += 1
            try:
                version.save(
                    update_fields=[
                        "status",
                        "activated_by",
                        "activated_at",
                        "version",
                        "updated_at",
                    ]
                )
            except ValidationError as exc:
                raise WorkflowGovernanceError("invalid_transition", str(exc), 409) from exc
            action = "activated"
        else:
            raise WorkflowGovernanceError("unsupported_type", "Unsupported workflow change.", 400)

        definition.version += 1
        definition.save(update_fields=["version", "updated_at"])
        return {
            **_snapshot(version),
            "before": before,
            "action": action,
            "definition_version": definition.version,
            "effective_at": change.effective_at.isoformat(),
            "replaced_version_id": (
                str(active.id)
                if change.change_type == "workflow_activate" and active is not None
                else None
            ),
        }


def retire_workflow_version(
    *,
    version_id,
    tenant,
    organization,
    actor,
    expected_version: int,
    reason: str,
    correlation_id: str = "",
) -> dict:
    """Retire a draft/validated version or withdraw an active one.

    This is a Tier-1 safety action under ADR-034: direct permission, no
    maker-checker delay, but an explicit reason and transactional evidence.
    """
    if not isinstance(reason, str) or not reason.strip():
        raise WorkflowGovernanceError("reason_required", "A retirement reason is required.", 400)

    with transaction.atomic():
        version_ref = (
            WorkflowVersion.objects.filter(
                id=version_id,
                tenant=tenant,
                organization=organization,
            )
            .only("definition_id")
            .first()
        )
        if version_ref is None:
            raise WorkflowGovernanceError("not_found", "Workflow version was not found.", 404)
        definition = (
            WorkflowDefinition.objects.select_for_update()
            .filter(
                id=version_ref.definition_id,
                tenant=tenant,
                organization=organization,
            )
            .first()
        )
        if definition is None:
            raise WorkflowGovernanceError("not_found", "Workflow definition was not found.", 404)
        version = (
            WorkflowVersion.objects.select_for_update()
            .filter(
                id=version_id,
                tenant=tenant,
                organization=organization,
                definition=definition,
            )
            .first()
        )
        if version is None:
            raise WorkflowGovernanceError("not_found", "Workflow version was not found.", 404)
        if version.version != expected_version:
            raise WorkflowGovernanceError(
                "version_conflict", "Workflow version changed; reload before retiring.", 409
            )
        if version.status == WorkflowVersion.Status.RETIRED:
            raise WorkflowGovernanceError(
                "invalid_state", "Workflow version is already retired.", 409
            )
        if version.status == WorkflowVersion.Status.PUBLISHED:
            raise WorkflowGovernanceError(
                "invalid_state",
                "A published inactive version cannot be retired through the Tier-1 safety path.",
                409,
            )

        before = _snapshot(version)
        now = timezone.now()
        version.status = WorkflowVersion.Status.RETIRED
        version.retired_by = actor
        version.retired_at = now
        version.version += 1
        try:
            version.save(
                update_fields=["status", "retired_by", "retired_at", "version", "updated_at"]
            )
        except ValidationError as exc:
            raise WorkflowGovernanceError("invalid_transition", str(exc), 409) from exc

        definition.version += 1
        definition.save(update_fields=["version", "updated_at"])
        after = {**_snapshot(version), "reason": reason.strip()}
        record_audit_event(
            tenant=tenant,
            actor=actor,
            action="workflow.version.retired",
            target_type="workflow_version",
            target_id=version.id,
            before=before,
            after=after,
            correlation_id=correlation_id,
            source="workflow_governance",
            acting_for_user_id=None,
            delegation_id=None,
            delegation_grant_id=None,
        )
        enqueue_event(
            tenant=tenant,
            event_type="workflow.version.retired",
            aggregate_type="workflow_version",
            aggregate_id=version.id,
            payload=after,
            correlation_id=correlation_id,
        )
        return after
