from __future__ import annotations

from django.db import models

from platform_core.tenants.models import Tenant
from shared.ids import uuid7


class OutboxEvent(models.Model):
    """Transactional outbox: written in the same transaction as the change."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="outbox_events", null=True, blank=True
    )
    event_type = models.CharField(max_length=128)
    aggregate_type = models.CharField(max_length=128)
    aggregate_id = models.CharField(max_length=128)
    payload = models.JSONField(default=dict)
    occurred_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)
    correlation_id = models.CharField(max_length=128, blank=True)

    class Meta:
        db_table = "outbox_events"
        ordering = ["occurred_at"]

    def __str__(self) -> str:
        return f"{self.event_type} {self.aggregate_type}:{self.aggregate_id}"
