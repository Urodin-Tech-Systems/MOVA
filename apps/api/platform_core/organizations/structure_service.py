"""Organisational structure services (D1): units, placements, traversal.

Placements are the sole source of truth (ADR-033). Mutations take an
organisation-scoped advisory lock on PostgreSQL (no-op elsewhere) and
re-check cycles **after** locking. Moves are interval-preserving splits:
the placement covering ``effective_at`` is truncated and a new placement
continues to that row's previous end - no overlaps, gaps or history loss.
"""

from __future__ import annotations

from django.db import connection
from django.db.models import Q
from django.utils import timezone

from platform_core.organizations.models import (
    OrganizationalUnit,
    UnitPlacement,
    UnitRelationship,
    UnitType,
)
from shared.ids import uuid7

ROOT_CODE = "ROOT"
LARGE_SUBTREE_THRESHOLD = 25


def advisory_lock_org(organization_id) -> None:
    """Serialise hierarchy mutations per organisation (PostgreSQL only)."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"mova-structure:{organization_id}"],
        )


def valid_at_q(at):
    return Q(valid_from__lte=at) & (Q(valid_to__isnull=True) | Q(valid_to__gt=at))


def placement_at(unit_id, at):
    return (
        UnitPlacement.objects.filter(unit_id=unit_id)
        .filter(valid_at_q(at))
        .order_by("-valid_from")
        .first()
    )


def subtree_ids(unit_id, organization_id, at) -> set:
    """Unit plus all descendants at instant (CTE on PG, ORM walk elsewhere)."""
    if connection.vendor == "postgresql":
        sql = """
            WITH RECURSIVE sub(id) AS (
                SELECT %s::uuid
                UNION ALL
                SELECT p.unit_id FROM unit_placements p
                JOIN sub ON p.parent_unit_id = sub.id
                WHERE p.organization_id = %s::uuid
                  AND p.valid_from <= %s AND (p.valid_to IS NULL OR p.valid_to > %s)
            )
            SELECT id FROM sub
        """
        with connection.cursor() as cursor:
            cursor.execute(sql, [str(unit_id), str(organization_id), at, at])
            return {str(row[0]) for row in cursor.fetchall()}
    seen = {str(unit_id)}
    frontier = [unit_id]
    while frontier:
        children = (
            UnitPlacement.objects.filter(
                parent_unit_id__in=frontier, organization_id=organization_id
            )
            .filter(valid_at_q(at))
            .values_list("unit_id", flat=True)
        )
        frontier = [c for c in children if str(c) not in seen]
        seen.update(str(c) for c in frontier)
    return seen


def ancestor_ids(unit_id, organization_id, at) -> list:
    """Ancestors of unit at instant, nearest first (excluding unit itself)."""
    if connection.vendor == "postgresql":
        sql = """
            WITH RECURSIVE anc(id, parent_id) AS (
                SELECT u.id, p.parent_unit_id FROM organizational_units u
                JOIN unit_placements p ON p.unit_id = u.id
                WHERE u.id = %s::uuid AND p.valid_from <= %s
                  AND (p.valid_to IS NULL OR p.valid_to > %s)
                UNION ALL
                SELECT p.unit_id, p.parent_unit_id FROM unit_placements p
                JOIN anc ON p.unit_id = anc.parent_id
                WHERE p.organization_id = %s::uuid AND p.valid_from <= %s
                  AND (p.valid_to IS NULL OR p.valid_to > %s)
            )
            SELECT parent_id FROM anc WHERE parent_id IS NOT NULL
        """
        with connection.cursor() as cursor:
            cursor.execute(sql, [str(unit_id), at, at, str(organization_id), at, at])
            return [str(r[0]) for r in cursor.fetchall()]
    result = []
    current = unit_id
    for _ in range(1000):
        placement = placement_at(current, at)
        if placement is None or placement.parent_unit_id is None:
            break
        result.append(str(placement.parent_unit_id))
        current = placement.parent_unit_id
    return result


def get_root_unit(organization):
    return OrganizationalUnit.objects.filter(
        organization=organization,
        code=ROOT_CODE,
        unit_type__code="legal_entity",
    ).first()


def ensure_root_unit(organization, actor=None, valid_from=None):
    """Idempotently create the legal-entity root unit + placement."""
    # Serialise concurrent first-touch creation (e.g. parallel GETs on a
    # freshly created organisation) under the same org lock as mutations.
    advisory_lock_org(organization.id)
    existing = get_root_unit(organization)
    if existing is not None:
        return existing
    unit_type = UnitType.objects.get(code="legal_entity")
    valid_from = valid_from or organization.created_at or timezone.now()
    unit = OrganizationalUnit.objects.create(
        id=uuid7(),
        tenant_id=organization.tenant_id,
        organization=organization,
        unit_type=unit_type,
        code=ROOT_CODE,
        name=organization.name,
    )
    UnitPlacement.objects.create(
        id=uuid7(),
        tenant_id=organization.tenant_id,
        organization=organization,
        unit=unit,
        parent_unit=None,
        valid_from=valid_from,
        recorded_by=actor,
        reason="Organisation root (D1 backfill).",
    )
    return unit


def _validate_parent(organization, parent_unit, unit_id, at):
    if parent_unit is None:
        return
    if parent_unit.organization_id != organization.id:
        raise ValueError("Parent unit must belong to the same organization.")
    if unit_id is not None:
        if str(parent_unit.id) == str(unit_id):
            raise ValueError("A unit cannot be its own parent.")
        if str(parent_unit.id) in subtree_ids(unit_id, organization.id, at):
            raise ValueError("Move would create a cycle in the hierarchy.")


def create_unit(
    *, organization, actor, code, name, unit_type_code, parent_unit=None, valid_from=None
):
    advisory_lock_org(organization.id)
    try:
        unit_type = UnitType.objects.get(code=unit_type_code)
    except UnitType.DoesNotExist as exc:
        raise ValueError(f"Unknown unit type '{unit_type_code}'.") from exc
    if code == ROOT_CODE:
        raise ValueError("Code 'ROOT' is reserved for the organisation root.")
    parent = parent_unit or ensure_root_unit(organization, actor=actor)
    _validate_parent(organization, parent, None, valid_from or timezone.now())
    if not parent.unit_type.can_contain:
        raise ValueError("Parent unit type cannot contain children.")
    if OrganizationalUnit.objects.filter(
        tenant_id=organization.tenant_id,
        organization=organization,
        code=code,
        status__in=[OrganizationalUnit.Status.ACTIVE, OrganizationalUnit.Status.SUSPENDED],
    ).exists():
        raise ValueError(f"A unit with code '{code}' already exists in this organization.")
    unit = OrganizationalUnit.objects.create(
        id=uuid7(),
        tenant_id=organization.tenant_id,
        organization=organization,
        unit_type=unit_type,
        code=code,
        name=name,
    )
    UnitPlacement.objects.create(
        id=uuid7(),
        tenant_id=organization.tenant_id,
        organization=organization,
        unit=unit,
        parent_unit=parent,
        valid_from=valid_from or timezone.now(),
        recorded_by=actor,
        reason="Initial placement.",
    )
    return unit


def move_unit(*, organization, actor, unit, parent_unit, effective_at=None, reason=""):
    """Interval-preserving move; see module docstring. Caller holds atomic()."""
    advisory_lock_org(organization.id)
    root = get_root_unit(organization)
    if root is not None and str(unit.id) == str(root.id):
        raise ValueError("The organisation root unit cannot be moved.")
    if parent_unit is None:
        raise ValueError(
            "A non-root unit must have a parent; only the organisation root has no parent."
        )
    effective_at = effective_at or timezone.now()
    # Cycle check repeated after lock acquisition (concurrency safety).
    _validate_parent(organization, parent_unit, unit.id, effective_at)
    # Tier-2 guard re-checked after the lock: the subtree may have grown
    # since any caller-side pre-check.
    if (
        len(subtree_ids(unit.id, organization.id, effective_at)) > LARGE_SUBTREE_THRESHOLD
        and not (reason or "").strip()
    ):
        raise ValueError("A reason is required to move a large subtree (Tier-2).")
    if parent_unit is not None and not parent_unit.unit_type.can_contain:
        raise ValueError("Parent unit type cannot contain children.")
    covering = placement_at(unit.id, effective_at)
    if covering is None:
        raise ValueError("No placement covers the effective time; it precedes the unit history.")
    if effective_at <= covering.valid_from:
        raise ValueError("Effective time must be after the covering placement starts.")
    if covering.parent_unit_id == (parent_unit.id if parent_unit else None):
        raise ValueError("Unit is already under the requested parent at that time.")
    previous_end = covering.valid_to
    covering.valid_to = effective_at
    covering.save(update_fields=["valid_to"])
    return UnitPlacement.objects.create(
        id=uuid7(),
        tenant_id=organization.tenant_id,
        organization=organization,
        unit=unit,
        parent_unit=parent_unit,
        valid_from=effective_at,
        valid_to=previous_end,
        reason=reason or "Move.",
        recorded_by=actor,
    )


def subtree_size(unit, organization, at=None):
    return len(subtree_ids(unit.id, organization.id, at or timezone.now()))


def validate_relationship_overlap(
    *, organization_id, from_unit_id, to_unit_id, relationship_type, valid_from, valid_to
):
    """Reject an identical typed relationship overlapping the same period."""
    advisory_lock_org(organization_id)
    qs = UnitRelationship.objects.filter(
        organization_id=organization_id,
        from_unit_id=from_unit_id,
        to_unit_id=to_unit_id,
        relationship_type=relationship_type,
    )
    if valid_to is not None:
        qs = qs.filter(valid_from__lt=valid_to)
    qs = qs.filter(Q(valid_to__isnull=True) | Q(valid_to__gt=valid_from))
    if qs.exists():
        raise ValueError("An overlapping relationship of this type already exists.")


def tree_as_at(*, organization, at=None):
    """Nested unit tree valid at instant (default now). Root first."""
    at = at or timezone.now()
    units = {
        str(u.id): u
        for u in OrganizationalUnit.objects.filter(organization=organization).select_related(
            "unit_type"
        )
    }
    placements = (
        UnitPlacement.objects.filter(organization=organization)
        .filter(valid_at_q(at))
        .order_by("valid_from")
    )
    parent_of = {}
    for placement in placements:
        if str(placement.unit_id) in units:
            parent_of[str(placement.unit_id)] = (
                str(placement.parent_unit_id) if placement.parent_unit_id else None
            )

    def node(unit_id, seen):
        unit = units[unit_id]
        children = sorted(
            (cid for cid, pid in parent_of.items() if pid == unit_id and cid not in seen),
            key=lambda cid: (units[cid].name.lower(), units[cid].code),
        )
        return {
            "id": str(unit.id),
            "code": unit.code,
            "name": unit.name,
            "unit_type": unit.unit_type.code,
            "status": unit.status,
            "sensitive_boundary": unit.sensitive_boundary,
            "version": unit.version,
            "children": [node(cid, seen | {cid}) for cid in children],
        }

    roots = [uid for uid, pid in parent_of.items() if pid is None]
    stray = [uid for uid in units if uid not in parent_of]
    result = [node(uid, {uid}) for uid in sorted(roots, key=lambda u: units[u].name.lower())]
    result += [node(uid, {uid}) for uid in sorted(stray, key=lambda u: units[u].name.lower())]
    return result
