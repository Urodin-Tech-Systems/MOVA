from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from platform_core.tenants.models import Tenant
from shared.ids import uuid7


class AuditEvent(models.Model):
    """Append-only audit record. The runtime role has no UPDATE/DELETE grant.

    D3.2 acting-as attribution: ``actor`` is always the actual authenticated
    user. When (and only when) an action was authorized *solely* through a
    legacy delegation, ``acting_for``/``delegation`` identify the delegating
    user and the exact delegation record. Direct actions store NULL in both
    fields; the pair is all-or-nothing (database constraint below).
    """

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="audit_events", null=True, blank=True
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="audit_events",
        null=True,
        blank=True,
    )
    acting_for = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="audit_events_acting_for",
        null=True,
        blank=True,
    )
    delegation = models.ForeignKey(
        "authorization.Delegation",
        on_delete=models.SET_NULL,
        related_name="audit_events",
        null=True,
        blank=True,
    )
    action = models.CharField(max_length=128)
    target_type = models.CharField(max_length=128, blank=True)
    target_id = models.CharField(max_length=128, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    correlation_id = models.CharField(max_length=128, blank=True)
    source = models.CharField(max_length=64, default="api")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "audit_events"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(acting_for__isnull=True, delegation__isnull=True)
                    | Q(acting_for__isnull=False, delegation__isnull=False)
                ),
                name="ck_audit_acting_pair",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if bool(self.acting_for_id) != bool(self.delegation_id):
            raise ValidationError(
                {"delegation": "acting_for and delegation must be set together."}
            )
        if self.delegation_id and self.tenant_id:
            if self.delegation.tenant_id != self.tenant_id:
                raise ValidationError({"delegation": "Delegation must belong to the tenant."})
            delegator_id = self.delegation.from_assignment.membership.user_id
            if self.acting_for_id != delegator_id:
                raise ValidationError(
                    {"acting_for": "acting_for must be the delegating user."}
                )

    def __str__(self) -> str:
        return f"{self.action} {self.target_type}:{self.target_id}"
