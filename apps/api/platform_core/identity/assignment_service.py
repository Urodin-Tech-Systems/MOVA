"""UnitAssignment / ReportingLine temporal services (D1).

No authorization code may import this module for assignment data, and
ReportingLine must never influence authorization (ADR-028). Overlap rules
are enforced here under the organisation advisory lock.
"""

from __future__ import annotations

from django.db.models import Q

from platform_core.identity.models import ReportingLine, UnitAssignment
from platform_core.organizations.structure_service import advisory_lock_org


def _overlap_qs(model, valid_from, valid_to):
    # Existing rows whose half-open period intersects [valid_from, valid_to).
    base = model.objects.all()
    if valid_to is not None:
        base = base.filter(valid_from__lt=valid_to)
    base = base.filter(Q(valid_to__isnull=True) | Q(valid_to__gt=valid_from))
    return base


def validate_assignment_overlap(
    *,
    organization_id,
    user_id,
    unit_id,
    kind,
    valid_from,
    valid_to,
    is_primary=False,
    exclude_id=None,
):
    advisory_lock_org(organization_id)
    qs = _overlap_qs(UnitAssignment, valid_from, valid_to).exclude(
        status=UnitAssignment.Status.REVOKED
    )
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    # Same user+unit+kind may not overlap.
    if qs.filter(
        organization_id=organization_id, user_id=user_id, unit_id=unit_id, kind=kind
    ).exists():
        raise ValueError(
            "An overlapping assignment of this kind already exists for this user and unit."
        )
    # At most one primary manager per unit at any instant.
    if kind == UnitAssignment.Kind.MANAGER:
        if (
            qs.filter(unit_id=unit_id, kind=UnitAssignment.Kind.MANAGER)
            .exclude(user_id=user_id)
            .exists()
        ):
            raise ValueError("Another primary manager already covers this unit for that period.")
    if kind == UnitAssignment.Kind.ACTING_MANAGER:
        if (
            qs.filter(unit_id=unit_id, kind=UnitAssignment.Kind.ACTING_MANAGER)
            .exclude(user_id=user_id)
            .exists()
        ):
            raise ValueError("Another acting manager already covers this unit for that period.")
    # One primary (membership) assignment per user per organisation at a time.
    # Only enforced when the new row is itself primary; a non-primary member
    # row may overlap an existing primary row.
    if kind == UnitAssignment.Kind.MEMBER and is_primary:
        primary_qs = qs.filter(
            organization_id=organization_id,
            user_id=user_id,
            kind=UnitAssignment.Kind.MEMBER,
            is_primary=True,
        )
        if exclude_id:
            primary_qs = primary_qs.exclude(id=exclude_id)
        if primary_qs.exists():
            raise ValueError("User already has a primary unit assignment for that period.")


def validate_reporting_overlap(
    *,
    organization_id,
    user_id,
    manager_id,
    unit_id,
    line_type,
    valid_from,
    valid_to,
    exclude_id=None,
):
    advisory_lock_org(organization_id)
    qs = _overlap_qs(ReportingLine, valid_from, valid_to).exclude(
        status=ReportingLine.Status.REVOKED
    )
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    clash = qs.filter(
        organization_id=organization_id,
        user_id=user_id,
        manager_id=manager_id,
        line_type=line_type,
        unit_id=unit_id,
    )
    if clash.exists():
        raise ValueError("An overlapping reporting line already exists.")
