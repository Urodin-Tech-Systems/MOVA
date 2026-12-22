"""Workflow definition persistence, lifecycle and validation (D4.1/D4.2, ADR-032).

This app stores organisation-scoped workflow definitions and their versioned,
structured configuration documents. D4.2 adds the strict schema validator and
blocks invalid configurations from entering the ``validated`` lifecycle state
through model/service saves. It does not execute workflows, simulate routes
(D4.3), or expose APIs (D4.4).

Database enforcement mirrors the rest of Platform Core: tenant/organisation
ownership is checked in application validation and locked by PostgreSQL
triggers, published versions are immutable, retired versions are terminal, and
at most one active version may exist per definition.
"""
from __future__ import annotations

import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant
from platform_core.workflow.validation import validate_configuration
from shared.ids import uuid7

CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
validate_stable_code = RegexValidator(
    CODE_RE,
    "Enter a stable code using letters, digits, '_', '.', ':' or '-'.",
)


class WorkflowDefinition(models.Model):
    """Stable, organisation-scoped workflow definition identity.

    The definition groups immutable ``WorkflowVersion`` rows. Its code, domain
    and transaction-type fields form the stable matcher used by later slices;
    this slice only persists and protects them. ``version`` is optimistic
    concurrency metadata, incremented by future state-changing services.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="workflow_definitions"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="workflow_definitions"
    )
    code = models.CharField(max_length=64, validators=[validate_stable_code])
    domain = models.CharField(max_length=64, validators=[validate_stable_code])
    transaction_type = models.CharField(max_length=64, validators=[validate_stable_code])
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    version = models.PositiveIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workflow_definitions"
        ordering = ["organization_id", "code"]
        indexes = [
            models.Index(
                fields=["tenant", "organization", "status"], name="idx_wfdef_tenant_org_status"
            ),
            models.Index(
                fields=["tenant", "organization", "domain", "transaction_type"],
                name="idx_wfdef_tenant_org_matcher",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "organization", "code"],
                name="uniq_workflow_definition_code_per_org",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_wfdef_version_positive",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "archived"]),
                name="ck_wfdef_status_choices",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.organization_id and self.tenant_id:
            if self.organization.tenant_id != self.tenant_id:
                raise ValidationError(
                    {"organization": "Organization must belong to the definition tenant."}
                )

    def save(self, *args, **kwargs):
        if self.pk:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values("tenant_id", "organization_id")
                .first()
            )
            if previous is not None and (
                previous["tenant_id"] != self.tenant_id
                or previous["organization_id"] != self.organization_id
            ):
                raise ValidationError(
                    "Workflow definition tenant and organization ownership is immutable."
                )
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.code} ({self.domain}/{self.transaction_type})"


class WorkflowVersion(models.Model):
    """One versioned configuration document for a workflow definition.

    ``sequence`` is the stable 1-based version number within the definition.
    ``configuration`` is the versioned structured document validated by the
    strict D4.2 schema. ``schema_version`` is the explicit, non-authoritative
    storage copy of the document's ``schema_version`` used for database and
    lifecycle guards; it is derived from ``configuration`` on save.

    Lifecycle: draft -> validated -> published -> active -> retired. Published
    content is frozen; later changes require a new version. A retired version
    is terminal and can never become active again. The partial unique
    constraint enforces at most one active version per definition.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        VALIDATED = "validated", "Validated"
        PUBLISHED = "published", "Published"
        ACTIVE = "active", "Active"
        RETIRED = "retired", "Retired"

    ALLOWED_TRANSITIONS: dict[str, set[str]] = {
        Status.DRAFT: {Status.DRAFT, Status.VALIDATED, Status.RETIRED},
        Status.VALIDATED: {
            Status.DRAFT,
            Status.VALIDATED,
            Status.PUBLISHED,
            Status.RETIRED,
        },
        Status.PUBLISHED: {Status.PUBLISHED, Status.ACTIVE, Status.RETIRED},
        Status.ACTIVE: {Status.ACTIVE, Status.RETIRED},
        Status.RETIRED: {Status.RETIRED},
    }
    PUBLICATION_LOCKED_STATUSES = {
        Status.PUBLISHED,
        Status.ACTIVE,
        Status.RETIRED,
    }
    VALIDATION_REQUIRED_STATUSES = {
        Status.VALIDATED,
        Status.PUBLISHED,
        Status.ACTIVE,
    }

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="workflow_versions"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="workflow_versions"
    )
    definition = models.ForeignKey(
        WorkflowDefinition, on_delete=models.PROTECT, related_name="versions"
    )
    sequence = models.PositiveIntegerField()
    configuration = models.JSONField(default=dict, blank=True)
    schema_version = models.PositiveIntegerField(null=True, blank=True, editable=False)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.DRAFT)

    # Publication/lifecycle evidence. Actors are nullable after deletion while
    # the corresponding timestamps remain as durable evidence.
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="workflow_versions_published",
        null=True,
        blank=True,
    )
    published_at = models.DateTimeField(null=True, blank=True)
    activated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="workflow_versions_activated",
        null=True,
        blank=True,
    )
    activated_at = models.DateTimeField(null=True, blank=True)
    retired_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="workflow_versions_retired",
        null=True,
        blank=True,
    )
    retired_at = models.DateTimeField(null=True, blank=True)

    # Optimistic concurrency metadata; workflow version sequence is separate.
    version = models.PositiveIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workflow_versions"
        ordering = ["definition_id", "sequence"]
        indexes = [
            models.Index(
                fields=["tenant", "organization", "status"], name="idx_wfver_tenant_org_status"
            ),
            models.Index(
                fields=["definition", "status"], name="idx_wfver_definition_status"
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["definition", "sequence"],
                name="uniq_workflow_version_sequence_per_definition",
            ),
            models.UniqueConstraint(
                fields=["definition"],
                condition=Q(status="active"),
                name="uniq_active_workflow_version_per_definition",
            ),
            models.CheckConstraint(
                condition=Q(sequence__gte=1),
                name="ck_wfversion_sequence_positive",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_wfversion_version_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status__in=["draft", "validated"],
                        published_at__isnull=True,
                        activated_at__isnull=True,
                        retired_at__isnull=True,
                    )
                    | Q(
                        status="published",
                        published_at__isnull=False,
                        activated_at__isnull=True,
                        retired_at__isnull=True,
                    )
                    | Q(
                        status="active",
                        published_at__isnull=False,
                        activated_at__isnull=False,
                        retired_at__isnull=True,
                    )
                    | Q(status="retired", retired_at__isnull=False)
                ),
                name="ck_wfversion_lifecycle_metadata",
            ),
            models.CheckConstraint(
                condition=Q(activated_at__isnull=True) | Q(published_at__isnull=False),
                name="ck_wfversion_activation_requires_publication",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(published_by__isnull=True) | Q(published_at__isnull=False))
                    & (Q(activated_by__isnull=True) | Q(activated_at__isnull=False))
                    & (Q(retired_by__isnull=True) | Q(retired_at__isnull=False))
                ),
                name="ck_wfversion_actor_timestamps",
            ),
            models.CheckConstraint(
                condition=Q(schema_version__isnull=True) | Q(schema_version__gte=1),
                name="ck_wfversion_schema_version_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status__in=["draft", "retired"])
                    | Q(schema_version__isnull=False)
                ),
                name="ck_wfversion_validated_requires_schema_version",
            ),
        ]

    @staticmethod
    def _format_configuration_issues(issues) -> list[str]:
        return [
            f"{issue.path}: [{issue.code}] {issue.message}" for issue in issues
        ]

    def _configuration_errors(self) -> list[str]:
        result = validate_configuration(self.configuration)
        if result.valid:
            return []
        return self._format_configuration_issues(result.issues)

    def _sync_configuration_schema_version(self) -> None:
        raw_version = (
            self.configuration.get("schema_version")
            if isinstance(self.configuration, dict)
            else None
        )
        if isinstance(raw_version, int) and not isinstance(raw_version, bool) and raw_version >= 1:
            self.schema_version = raw_version
        else:
            self.schema_version = None

    def clean(self) -> None:
        super().clean()
        errors: dict[str, list[str]] = {}
        self._sync_configuration_schema_version()

        if self.organization_id and self.tenant_id:
            if self.organization.tenant_id != self.tenant_id:
                errors.setdefault("organization", []).append(
                    "Organization must belong to the version tenant."
                )
        if self.definition_id:
            if self.tenant_id and self.definition.tenant_id != self.tenant_id:
                errors.setdefault("definition", []).append(
                    "Definition must belong to the version tenant."
                )
            if self.organization_id and self.definition.organization_id != self.organization_id:
                errors.setdefault("definition", []).append(
                    "Definition must belong to the version organization."
                )
        if not isinstance(self.configuration, dict):
            errors.setdefault("configuration", []).append(
                "Configuration must be a structured JSON object."
            )
        elif self.status in self.VALIDATION_REQUIRED_STATUSES:
            errors.setdefault("configuration", []).extend(
                self._configuration_errors()
            )
        if errors:
            raise ValidationError(errors)

    def _assert_ownership_consistency(self) -> None:
        organization_tenant = (
            Organization.objects.filter(pk=self.organization_id)
            .values_list("tenant_id", flat=True)
            .first()
        )
        definition = (
            WorkflowDefinition.objects.filter(pk=self.definition_id)
            .values("tenant_id", "organization_id")
            .first()
        )
        if (
            organization_tenant != self.tenant_id
            or definition is None
            or definition["tenant_id"] != self.tenant_id
            or definition["organization_id"] != self.organization_id
        ):
            raise ValidationError(
                "Workflow version tenant and organization must match its definition."
            )

    def _assert_lifecycle_update(self, previous: dict) -> None:
        if previous["status"] == self.Status.RETIRED:
            raise ValidationError(
                "Retired workflow versions are terminal, immutable and cannot be "
                "reactivated."
            )
        if previous["status"] != self.status:
            allowed = self.ALLOWED_TRANSITIONS.get(previous["status"], set())
            if self.status not in allowed:
                raise ValidationError(
                    {
                        "status": (
                            f"Invalid workflow version lifecycle transition from "
                            f"{previous['status']} to {self.status}."
                        )
                    }
                )
        if previous["status"] in self.PUBLICATION_LOCKED_STATUSES:
            # Published content and publication evidence are frozen. Only the
            # defined lifecycle metadata columns may advance.
            for field in (
                "sequence",
                "configuration",
                "schema_version",
                "created_at",
                "published_at",
                "published_by_id",
            ):
                if previous[field] != getattr(self, field):
                    raise ValidationError(
                        "Published workflow versions are immutable; create a new version."
                    )

            activation_changed = (
                previous["activated_at"] != self.activated_at
                or previous["activated_by_id"] != self.activated_by_id
            )
            if activation_changed and not (
                previous["status"] == self.Status.PUBLISHED
                and self.status == self.Status.ACTIVE
                and previous["activated_at"] is None
                and previous["activated_by_id"] is None
            ):
                raise ValidationError(
                    "Published workflow versions are immutable; activation evidence "
                    "may only be set on activation."
                )

            retirement_changed = (
                previous["retired_at"] != self.retired_at
                or previous["retired_by_id"] != self.retired_by_id
            )
            if retirement_changed and not (
                previous["status"] != self.Status.RETIRED
                and self.status == self.Status.RETIRED
                and previous["retired_at"] is None
                and previous["retired_by_id"] is None
            ):
                raise ValidationError(
                    "Published workflow versions are immutable; retirement evidence "
                    "may only be set on retirement."
                )
        elif (
            self.retired_at is not None
            or self.retired_by_id is not None
        ) and self.status != self.Status.RETIRED:
            raise ValidationError(
                {"status": "Retirement evidence requires the retired status."}
            )

    def save(self, *args, **kwargs):
        previous = None
        if self.pk:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values(
                    "tenant_id",
                    "organization_id",
                    "definition_id",
                    "sequence",
                    "configuration",
                    "schema_version",
                    "status",
                    "created_at",
                    "published_at",
                    "published_by_id",
                    "activated_at",
                    "activated_by_id",
                    "retired_at",
                    "retired_by_id",
                )
                .first()
            )
        if previous is None:
            if self.status != self.Status.DRAFT:
                raise ValidationError(
                    {
                        "status": (
                            "Workflow versions must be created as drafts and advanced "
                            "through lifecycle transitions."
                        )
                    }
                )
            if any(
                value is not None
                for value in (
                    self.published_at,
                    self.published_by_id,
                    self.activated_at,
                    self.activated_by_id,
                    self.retired_at,
                    self.retired_by_id,
                )
            ):
                raise ValidationError(
                    {
                        "status": (
                            "Lifecycle evidence cannot be supplied when creating "
                            "a workflow version."
                        )
                    }
                )
            self._sync_configuration_schema_version()
            self._assert_ownership_consistency()
        else:
            if (
                previous["tenant_id"] != self.tenant_id
                or previous["organization_id"] != self.organization_id
                or previous["definition_id"] != self.definition_id
            ):
                raise ValidationError(
                    "Workflow version tenant, organization and definition ownership "
                    "is immutable."
                )
            config_changed = previous["configuration"] != self.configuration
            if not config_changed and previous["schema_version"] != self.schema_version:
                if previous["status"] in self.PUBLICATION_LOCKED_STATUSES:
                    raise ValidationError(
                        "Published workflow versions are immutable; schema_version "
                        "cannot change."
                    )
                raise ValidationError(
                    {
                        "schema_version": (
                            "schema_version is derived from configuration and cannot "
                            "be changed directly."
                        )
                    }
                )
            self._sync_configuration_schema_version()
            self._assert_lifecycle_update(previous)

        # Django honours update_fields literally. Keep the derived column in
        # step whenever the source configuration is persisted.
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "configuration" in update_fields:
            kwargs["update_fields"] = set(update_fields) | {"schema_version"}

        if self.status in self.VALIDATION_REQUIRED_STATUSES:
            issues = self._configuration_errors()
            if issues:
                raise ValidationError({"configuration": issues})
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status in self.PUBLICATION_LOCKED_STATUSES:
            raise ValidationError("Published or retired workflow versions cannot be deleted.")
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.definition_id} v{self.sequence} ({self.status})"
