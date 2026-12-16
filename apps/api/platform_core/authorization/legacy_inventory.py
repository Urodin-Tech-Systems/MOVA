"""Read-only inventory/classification of legacy Delegation rows (D3.3, hardened D3.6a).

Legacy delegations grant the source role's *entire* bundle (ADR-030
defect). This module only *classifies* them to support a later controlled
conversion decision: it never creates DelegationGrants, never mutates
legacy rows, and is safe to re-run (read-only SELECTs, deterministic
ordering). Output contains IDs and permission codes only -- no emails,
names, secrets, or other personal data.

RLS-safe coverage (D3.6a)
-------------------------
Most authorization tables are FORCE-RLS isolated by tenant and, where
organization-bound, by organization (``tenants`` policy: ``id =
mova_current_tenant()``; ``delegations``/``role_permissions``: tenant
only; ``access_scopes``/``roles``: tenant + org-null-or-current-org;
``role_assignments``: tenant + scope-org-null-or-current-org;
``organizational_units``: tenant + current-org). A single unscoped query
under the restricted ``mova_app`` role therefore sees *nothing*, which
must never be mistaken for an empty inventory. This module therefore:

- enumerates tenants when the current role can see the ``tenants`` table,
  or accepts an explicit tenant-id list;
- inventories each tenant inside ``tenant_context(tenant_id, org_id)``
  passes -- one pass with no organization (tenant/self-scoped sources)
  plus one pass per organization -- verifying the PostgreSQL
  ``app.current_tenant``/``app.current_organization`` settings match the
  pass before querying;
- records per-tenant success/failure explicitly. A tenant with zero
  records (verified visible) is reported ``ok`` with ``total: 0``; a
  tenant that cannot be inspected lands in ``failures`` and makes the
  whole report ``complete: false``. If tenant enumeration yields no
  tenants on PostgreSQL under a role without BYPASSRLS/superuser, the
  report is incomplete rather than a successful zero;
- precomputes organization statuses, unit statuses (per organization
  context) and active organization memberships per tenant, eliminating
  per-record membership queries, and streams delegations in batches.

Classifications (first match wins, in this order):
- ``revoked``: status is revoked.
- ``expired``: effective_to at/before now.
- ``invalid_source``: source/membership/scope authority missing or
  inconsistent (tenant mismatches, self-delegation, source assignment
  suspended/revoked/expired or role archived/inaccessible, delegator or
  recipient tenant membership inactive, delegator/recipient not a member
  of the scope organization when the scope is organization-bound,
  scope organization/unit missing or inactive).
- ``ambiguous``: scope cannot be mapped to a DelegationGrant scope
  (``self`` scope, or unit scope whose unit organization is inconsistent).
- ``unsafe_permission_set``: the legacy bundle cannot be represented
  safely as an explicit subset (empty bundle, unknown/platform codes).
- ``valid_requires_governance``: otherwise valid, but the bundle contains
  sensitive permissions, so conversion would need Tier-2 approval.
- ``valid``: representable as an explicit subset under ADR-030 rules.

Expiry conversion blockers (separate from classification): a ``valid`` /
``valid_requires_governance`` record whose window is open-ended
(``effective_to`` is NULL), exceeds the new model's 90-day maximum
(``DELEGATION_GRANT_MAX_DURATION``), or has not yet taken effect carries
those entries in ``conversion_blockers`` (and as reason codes). Such a
record is *not* silently convertible: open-ended/long windows would
require truncating or extending authority, both forbidden without an
explicit product-owner policy. Classification never mutates anything;
disposition is a separate, human decision.

Fingerprint
-----------
Each record carries ``fingerprint``: the SHA-256 hex digest of the
canonical JSON (``json.dumps(..., sort_keys=True, separators=(",",
":"))``, UTF-8) of exactly these material fields::

    legacy_id, tenant_id, status, effective_from, effective_to,
    created_at, updated_at, from_assignment_id, to_membership_id,
    delegator_user_id, recipient_user_id, delegator_membership_id,
    recipient_membership_id,
    source_assignment {id, status, version, effective_from,
                       effective_to, membership_id},
    role {id, code, status, organization_id},
    permission_codes (sorted), scope {scope_type, organization_id,
    unit_id}, evidence {delegator_tenant_membership_active,
    recipient_tenant_membership_active,
    delegator_organization_membership_active,
    recipient_organization_membership_active, organization_status,
    unit_status}

Datetimes are ISO-8601 strings (or null). The fingerprint deliberately
excludes ``now`` and the classification itself: it proves the underlying
record material is unchanged between inventory and a later conversion,
which must re-classify under lock and compare fingerprints. For a
catch-all record whose source assignment is RLS-invisible (see
``_classify_inaccessible_source``), the source-assignment, role, scope
and delegator fields are null and ``permission_codes`` is empty: the
fingerprint then covers exactly the delegation's visible plain fields
plus the recipient evidence that could be read.
"""

from __future__ import annotations

import hashlib
import json

from django.core.exceptions import ObjectDoesNotExist
from django.db import connection
from django.utils import timezone

VALID = "valid"
VALID_REQUIRES_GOVERNANCE = "valid_requires_governance"
REVOKED = "revoked"
EXPIRED = "expired"
INVALID_SOURCE = "invalid_source"
AMBIGUOUS = "ambiguous"
UNSAFE_PERMISSION_SET = "unsafe_permission_set"

CLASSIFICATIONS = (
    VALID,
    VALID_REQUIRES_GOVERNANCE,
    REVOKED,
    EXPIRED,
    INVALID_SOURCE,
    AMBIGUOUS,
    UNSAFE_PERMISSION_SET,
)


class InventoryCoverageError(RuntimeError):
    """Tenant coverage could not be established; inventory is incomplete."""


def _iso(value):
    return value.isoformat() if value else None


def legacy_record_fingerprint(data: dict) -> str:
    """SHA-256 of canonical JSON of the material fields in ``data``."""

    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _role_can_bypass_rls() -> bool:
    """True when the current PostgreSQL role ignores RLS (superuser/BYPASSRLS)."""

    if connection.vendor != "postgresql":
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        )
        row = cursor.fetchone()
    return bool(row and (row[0] or row[1]))


def _enumerate_tenant_ids() -> list:
    """All tenant ids visible to the current role, ordered by id."""

    from platform_core.tenants.models import Tenant

    ids = list(Tenant.objects.order_by("id").values_list("id", flat=True))
    if ids:
        return ids
    if connection.vendor == "postgresql" and not _role_can_bypass_rls():
        raise InventoryCoverageError(
            "Tenant enumeration returned no tenants under a role subject to "
            "FORCE RLS; coverage cannot be proven. Supply tenant ids "
            "explicitly (e.g. --tenant-id) so each tenant is inventoried "
            "inside its own tenant context."
        )
    return ids


def _assert_pg_context(tenant_id, organization_id) -> None:
    """Verify transaction-local RLS settings match this pass (PostgreSQL)."""

    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_setting('app.current_tenant', true), "
            "current_setting('app.current_organization', true)"
        )
        current_tenant, current_org = cursor.fetchone()
    if str(current_tenant or "") != str(tenant_id):
        raise InventoryCoverageError(
            f"Tenant context mismatch: expected {tenant_id}, "
            f"database reports {current_tenant!r}."
        )
    expected_org = str(organization_id) if organization_id else ""
    if str(current_org or "") != expected_org:
        raise InventoryCoverageError(
            f"Organization context mismatch: expected {expected_org!r}, "
            f"database reports {current_org!r}."
        )


def _classify_inaccessible_source(delegation, *, now, include_fingerprint_payload=False) -> dict:
    """Classify a catch-all delegation whose source assignment cannot be
    read in the current RLS context (D3.6a.1).

    Only the delegation's own plain fields (and, when visible, the
    recipient membership) are used. Classification precedence mirrors
    ``_classify_one``: revoked and expired windows keep their classes;
    anything else is ``invalid_source`` with ``missing_source_assignment``
    -- the assignment may exist but is invisible under FORCE RLS (for
    example a scope organization belonging to another tenant), which is
    precisely the anomaly conversion must not touch. Never ``valid``.
    """

    from platform_core.authorization.models import DELEGATION_GRANT_MAX_DURATION

    reasons: list[str] = []
    if delegation.status == delegation.Status.REVOKED:
        classification = REVOKED
        reasons.append("legacy_status_revoked")
    elif delegation.effective_to and delegation.effective_to <= now:
        classification = EXPIRED
        reasons.append("effective_window_ended")
    else:
        classification = INVALID_SOURCE
        reasons.append("missing_source_assignment")

    open_ended = delegation.effective_to is None
    if delegation.effective_from and delegation.effective_to:
        window_days = (
            delegation.effective_to - delegation.effective_from
        ).total_seconds() / 86400
    else:
        window_days = None
    exceeds_max = (
        window_days is not None
        and (delegation.effective_to - delegation.effective_from)
        > DELEGATION_GRANT_MAX_DURATION
    )
    not_yet_effective = bool(
        delegation.effective_from and delegation.effective_from > now
    )
    if classification != REVOKED:
        if open_ended:
            reasons.append("open_ended_expiry")
        if exceeds_max:
            reasons.append("window_exceeds_90_days")

    try:
        recipient_membership = delegation.to_membership
    except ObjectDoesNotExist:
        recipient_membership = None
    recipient_id = recipient_membership.user_id if recipient_membership else None

    evidence = {
        "delegator_tenant_membership_active": None,
        "recipient_tenant_membership_active": (
            bool(recipient_membership.is_active)
            if recipient_membership is not None
            else None
        ),
        "delegator_organization_membership_active": None,
        "recipient_organization_membership_active": None,
        "organization_status": None,
        "unit_status": None,
    }
    fingerprint_data = {
        "legacy_id": str(delegation.id),
        "tenant_id": str(delegation.tenant_id),
        "status": delegation.status,
        "effective_from": _iso(delegation.effective_from),
        "effective_to": _iso(delegation.effective_to),
        "created_at": _iso(delegation.created_at),
        "updated_at": _iso(delegation.updated_at),
        "from_assignment_id": (
            str(delegation.from_assignment_id)
            if delegation.from_assignment_id
            else None
        ),
        "to_membership_id": (
            str(delegation.to_membership_id) if delegation.to_membership_id else None
        ),
        "delegator_user_id": None,
        "recipient_user_id": str(recipient_id) if recipient_id else None,
        "delegator_membership_id": None,
        "recipient_membership_id": (
            str(delegation.to_membership_id) if delegation.to_membership_id else None
        ),
        "source_assignment": None,
        "role": None,
        "permission_codes": [],
        "scope": {"scope_type": None, "organization_id": None, "unit_id": None},
        "evidence": evidence,
    }
    result = {
        "legacy_id": str(delegation.id),
        "classification": classification,
        "reasons": reasons,
        "conversion_blockers": [classification],
        "fingerprint": legacy_record_fingerprint(fingerprint_data),
        "tenant_id": str(delegation.tenant_id),
        "delegator_user_id": None,
        "recipient_user_id": str(recipient_id) if recipient_id else None,
        "delegator_membership_id": None,
        "recipient_membership_id": (
            str(delegation.to_membership_id) if delegation.to_membership_id else None
        ),
        "source_assignment_id": (
            str(delegation.from_assignment_id)
            if delegation.from_assignment_id
            else None
        ),
        "source_assignment_status": None,
        "source_assignment_version": None,
        "source_role_id": None,
        "source_role_code": None,
        "source_role_status": None,
        "permission_codes": [],
        "contains_sensitive_permissions": False,
        "scope": fingerprint_data["scope"],
        "membership_evidence": evidence,
        "expiry_evidence": {
            "open_ended": open_ended,
            "window_days": window_days,
            "exceeds_90_day_maximum": exceeds_max,
            "not_yet_effective": not_yet_effective,
        },
        "status": delegation.status,
        "effective_from": _iso(delegation.effective_from),
        "effective_to": _iso(delegation.effective_to),
        "created_at": _iso(delegation.created_at),
        "legacy_updated_at": _iso(delegation.updated_at),
    }
    if include_fingerprint_payload:
        result["fingerprint_payload"] = fingerprint_data
    return result


def classify_one_legacy_delegation(*, tenant_id, legacy_id, organization_id=None, now=None) -> dict:
    """Classify a single legacy record (D3.6b S1 preparation support).

    The caller must already be inside the correct ``tenant_context``
    (tenant, and organization when the source scope is org-bound) and,
    for conversion preparation, inside the transaction that holds the
    legacy row lock. This helper builds the same per-tenant evidence
    maps as the batch inventory and applies the same
    ``_classify_one`` / ``_classify_inaccessible_source`` logic, so the
    classification and fingerprint are identical to the batch report
    for the same record at the same ``now``. The returned record also
    carries ``fingerprint_payload`` (the exact canonical dict hashed),
    which the batch report does not expose.
    """
    from platform_core.authorization.models import Delegation
    from platform_core.authorization.registry import PERMISSIONS
    from platform_core.identity.models import OrganizationMembership
    from platform_core.organizations.models import Organization, OrganizationalUnit

    now = now or timezone.now()
    delegation = (
        Delegation.objects.filter(tenant_id=tenant_id, id=legacy_id)
        .select_related(
            "tenant",
            "from_assignment__role",
            "from_assignment__scope",
            "from_assignment__membership",
            "to_membership",
        )
        .prefetch_related("from_assignment__role__role_permissions__permission")
        .first()
    )
    if delegation is None:
        raise ObjectDoesNotExist("Legacy delegation not found in the active tenant context.")
    org_status = {
        str(org_id): status
        for org_id, status in Organization.objects.filter(tenant_id=tenant_id).values_list(
            "id", "status"
        )
    }
    active_org_memberships = {
        (str(org_id), str(user_id))
        for org_id, user_id in OrganizationMembership.objects.filter(
            tenant_id=tenant_id, is_active=True
        ).values_list("organization_id", "user_id")
    }
    unit_status: dict[str, str] = {}
    if organization_id is not None:
        unit_status = {
            str(unit_id): status
            for unit_id, status in OrganizationalUnit.objects.filter(
                tenant_id=tenant_id, organization_id=organization_id
            ).values_list("id", "status")
        }
    try:
        return _classify_one(
            delegation,
            now=now,
            permissions=PERMISSIONS,
            org_status=org_status,
            unit_status=unit_status,
            active_org_memberships=active_org_memberships,
            include_fingerprint_payload=True,
        )
    except ObjectDoesNotExist:
        return _classify_inaccessible_source(delegation, now=now, include_fingerprint_payload=True)


def classify_legacy_delegations(now=None, tenant_ids=None, batch_size=500) -> dict:
    """Return {generated_at, complete, environment, warnings, failures,
    tenants, total, counts, records}. Read-only.

    ``tenant_ids`` restricts inventory to those tenants (each verified
    inside its own context); ``None`` enumerates visible tenants.
    """

    from platform_core.authorization.models import Delegation
    from platform_core.authorization.registry import PERMISSIONS
    from platform_core.identity.models import OrganizationMembership
    from platform_core.organizations.models import Organization, OrganizationalUnit
    from platform_core.tenants.context import tenant_context
    from platform_core.tenants.models import Tenant

    now = now or timezone.now()
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    records: list[dict] = []
    counts = {name: 0 for name in CLASSIFICATIONS}
    tenants_report: list[dict] = []
    failures: list[dict] = []
    warnings: list[str] = []

    if tenant_ids is not None:
        # Deterministic order regardless of caller order; malformed ids fail loud.
        try:
            requested = sorted({str(t) for t in tenant_ids})
        except Exception as exc:  # pragma: no cover - defensive
            raise InventoryCoverageError(f"Invalid tenant id supplied: {exc}") from exc
        enumerated = requested
    else:
        try:
            enumerated = [str(t) for t in _enumerate_tenant_ids()]
            if not enumerated:
                warnings.append(
                    "Tenant enumeration returned no tenants; verified empty "
                    "for the current (RLS-bypassing) role."
                )
        except InventoryCoverageError as exc:
            failures.append({"tenant_id": None, "error": str(exc)})
            enumerated = []
        except Exception as exc:
            # Enumeration itself failed (e.g. database unreachable): report
            # an incomplete inventory rather than crashing or going silent.
            failures.append(
                {"tenant_id": None, "error": f"{type(exc).__name__}: {exc}"}
            )
            enumerated = []

    for tenant_id in enumerated:
        tenant_counts = {name: 0 for name in CLASSIFICATIONS}
        tenant_records: list[dict] = []
        seen_ids: set[str] = set()
        expected_total: int | None = None
        try:
            with tenant_context(tenant_id):
                _assert_pg_context(tenant_id, None)
                tenant = Tenant.objects.filter(id=tenant_id).first()
                if tenant is None:
                    raise InventoryCoverageError(
                        f"Tenant {tenant_id} is not visible inside its own "
                        "tenant context; cannot prove coverage."
                    )
                # Reconciliation baseline: the delegations policy is
                # tenant-scoped, so this counts every delegation for the
                # tenant regardless of its source scope organization.
                expected_total = Delegation.objects.filter(
                    tenant_id=tenant_id
                ).count()
                org_status = {
                    str(org_id): status
                    for org_id, status in Organization.objects.filter(
                        tenant_id=tenant_id
                    ).values_list("id", "status")
                }
                org_ids = sorted(org_status)
                active_org_memberships = {
                    (str(org_id), str(user_id))
                    for org_id, user_id in OrganizationMembership.objects.filter(
                        tenant_id=tenant_id, is_active=True
                    ).values_list("organization_id", "user_id")
                }
            # Passes: organization_id None (tenant/self scopes), then per org.
            for pass_org_id in [None, *org_ids]:
                unit_status: dict[str, str] = {}
                with tenant_context(tenant_id, pass_org_id):
                    _assert_pg_context(tenant_id, pass_org_id)
                    if pass_org_id is not None:
                        unit_status = {
                            str(unit_id): status
                            for unit_id, status in OrganizationalUnit.objects.filter(
                                tenant_id=tenant_id, organization_id=pass_org_id
                            ).values_list("id", "status")
                        }
                    if pass_org_id is None:
                        scope_filter = {"from_assignment__scope__organization__isnull": True}
                    else:
                        scope_filter = {"from_assignment__scope__organization_id": pass_org_id}
                    delegations = (
                        Delegation.objects.filter(tenant_id=tenant_id, **scope_filter)
                        .select_related(
                            "tenant",
                            "from_assignment__role",
                            "from_assignment__scope",
                            "from_assignment__membership",
                            "to_membership",
                        )
                        .prefetch_related(
                            "from_assignment__role__role_permissions__permission"
                        )
                        .order_by("created_at", "id")
                    )
                    for delegation in delegations.iterator(chunk_size=batch_size):
                        if str(delegation.id) in seen_ids:
                            continue
                        seen_ids.add(str(delegation.id))
                        try:
                            record = _classify_one(
                                delegation,
                                now=now,
                                permissions=PERMISSIONS,
                                org_status=org_status,
                                unit_status=unit_status,
                                active_org_memberships=active_org_memberships,
                            )
                        except ObjectDoesNotExist:
                            # A nested source relation (role/scope/
                            # membership) is RLS-invisible in this pass
                            # context: classify from visible plain fields
                            # instead of losing the whole tenant (D3.6a.1
                            # independent-QA defect DEFECT-QA361-1).
                            record = _classify_inaccessible_source(
                                delegation, now=now
                            )
                        tenant_records.append(record)
                        tenant_counts[record["classification"]] += 1
            # Catch-all: delegations whose source scope organization is not
            # among this tenant's organizations (e.g. another tenant's org
            # referenced by inconsistent data) match no per-organization
            # pass. Fetch any unseen remainder with a PLAIN query: joining
            # through from_assignment (a non-nullable FK, hence an INNER
            # JOIN) would silently drop rows whose assignment FORCE RLS
            # hides in this tenant-only context (D3.6a.1). Records whose
            # assignment cannot be read are classified from their visible
            # plain fields as invalid_source; never silently drop them,
            # and never call them valid.
            if expected_total is not None and len(seen_ids) != expected_total:
                with tenant_context(tenant_id, None):
                    _assert_pg_context(tenant_id, None)
                    remainder = (
                        Delegation.objects.filter(tenant_id=tenant_id)
                        .exclude(id__in=list(seen_ids))
                        .order_by("created_at", "id")
                    )
                    for delegation in remainder.iterator(chunk_size=batch_size):
                        if str(delegation.id) in seen_ids:
                            continue
                        seen_ids.add(str(delegation.id))
                        try:
                            _ = delegation.from_assignment  # probe; cached below
                        except ObjectDoesNotExist:
                            record = _classify_inaccessible_source(
                                delegation, now=now
                            )
                        else:
                            try:
                                record = _classify_one(
                                    delegation,
                                    now=now,
                                    permissions=PERMISSIONS,
                                    org_status=org_status,
                                    unit_status={},
                                    active_org_memberships=active_org_memberships,
                                )
                            except ObjectDoesNotExist:
                                # Assignment visible but a nested relation
                                # (role/scope/membership) is RLS-hidden:
                                # same plain-field classification, never
                                # silently drop the record.
                                record = _classify_inaccessible_source(
                                    delegation, now=now
                                )
                        tenant_records.append(record)
                        tenant_counts[record["classification"]] += 1
            if expected_total is not None and len(seen_ids) != expected_total:
                raise InventoryCoverageError(
                    f"Fetched {len(seen_ids)} of {expected_total} delegation(s) "
                    f"for tenant {tenant_id}; coverage cannot be proven."
                )
        except InventoryCoverageError as exc:
            failures.append({"tenant_id": str(tenant_id), "error": str(exc)})
            tenants_report.append(
                {
                    "tenant_id": str(tenant_id),
                    "status": "failed",
                    "total": 0,
                    "counts": tenant_counts,
                }
            )
            continue
        except Exception as exc:  # fail loud per tenant, keep other tenants
            failures.append(
                {"tenant_id": str(tenant_id), "error": f"{type(exc).__name__}: {exc}"}
            )
            tenants_report.append(
                {
                    "tenant_id": str(tenant_id),
                    "status": "failed",
                    "total": 0,
                    "counts": tenant_counts,
                }
            )
            continue
        records.extend(tenant_records)
        for name in CLASSIFICATIONS:
            counts[name] += tenant_counts[name]
        tenants_report.append(
            {
                "tenant_id": str(tenant_id),
                "status": "ok",
                "total": len(tenant_records),
                "counts": tenant_counts,
            }
        )

    records.sort(key=lambda r: (r["tenant_id"], r["created_at"] or "", r["legacy_id"]))
    environment = {
        "vendor": connection.vendor,
        "database": (connection.settings_dict.get("NAME") or ""),
    }
    return {
        "generated_at": _iso(now),
        "complete": not failures,
        "environment": environment,
        "warnings": warnings,
        "failures": failures,
        "tenants": tenants_report,
        "total": len(records),
        "counts": counts,
        "records": records,
    }


def _classify_one(delegation, *, now, permissions, org_status, unit_status,
                  active_org_memberships, include_fingerprint_payload=False) -> dict:
    from platform_core.authorization.models import DELEGATION_GRANT_MAX_DURATION

    reasons: list[str] = []
    source = delegation.from_assignment
    scope = source.scope if source else None
    role = source.role if source else None
    delegator_membership = source.membership if source else None
    recipient_membership = delegation.to_membership
    delegator_id = delegator_membership.user_id if delegator_membership else None
    recipient_id = recipient_membership.user_id if recipient_membership else None
    permission_codes = (
        sorted({rp.permission.code for rp in role.role_permissions.all()})
        if role
        else []
    )

    scope_org_id = str(scope.organization_id) if scope and scope.organization_id else None
    org_state = org_status.get(scope_org_id) if scope_org_id else None
    unit_id = str(scope.unit_id) if scope and scope.unit_id else None
    unit_state = unit_status.get(unit_id) if unit_id else None
    if scope_org_id:
        delegator_org_active = (
            (scope_org_id, str(delegator_id)) in active_org_memberships
            if delegator_id
            else None
        )
        recipient_org_active = (
            (scope_org_id, str(recipient_id)) in active_org_memberships
            if recipient_id
            else None
        )
    else:
        delegator_org_active = None
        recipient_org_active = None

    # Expiry evidence (classification-independent).
    open_ended = delegation.effective_to is None
    if delegation.effective_from and delegation.effective_to:
        window_days = (
            delegation.effective_to - delegation.effective_from
        ).total_seconds() / 86400
    else:
        window_days = None
    exceeds_max = (
        window_days is not None
        and (delegation.effective_to - delegation.effective_from)
        > DELEGATION_GRANT_MAX_DURATION
    )
    not_yet_effective = bool(
        delegation.effective_from and delegation.effective_from > now
    )

    classification: str | None = None
    if delegation.status == delegation.Status.REVOKED:
        classification = REVOKED
        reasons.append("legacy_status_revoked")
    elif delegation.effective_to and delegation.effective_to <= now:
        classification = EXPIRED
        reasons.append("effective_window_ended")
    else:
        invalid: list[str] = []
        if source is None:
            invalid.append("missing_source_assignment")
        else:
            if delegation.tenant_id != source.tenant_id:
                invalid.append("source_assignment_tenant_mismatch")
            if recipient_membership is None:
                invalid.append("recipient_membership_inaccessible")
            elif delegation.tenant_id != recipient_membership.tenant_id:
                invalid.append("recipient_membership_tenant_mismatch")
            if delegator_membership is None:
                invalid.append("delegator_membership_inaccessible")
            elif delegation.tenant_id != delegator_membership.tenant_id:
                invalid.append("delegator_membership_tenant_mismatch")
            if delegator_id and recipient_id and delegator_id == recipient_id:
                invalid.append("self_delegation")
            if source.status != "active":
                invalid.append(f"source_assignment_{source.status}")
            elif source.effective_to and source.effective_to <= now:
                invalid.append("source_assignment_expired")
            elif source.effective_from and source.effective_from > now:
                invalid.append("source_assignment_not_yet_effective")
            if role is None:
                invalid.append("source_role_inaccessible")
            elif role.status != "active":
                invalid.append("source_role_not_active")
            if scope is not None and scope.tenant_id != delegation.tenant_id:
                invalid.append("scope_tenant_mismatch")
            if role is not None and role.organization_id and scope is not None and (
                scope.organization_id != role.organization_id
            ):
                invalid.append("scope_organization_mismatch_with_role")
            # Membership / organization / unit active-state evidence.
            if delegator_membership is not None and not delegator_membership.is_active:
                invalid.append("delegator_tenant_membership_inactive")
            if recipient_membership is not None and not recipient_membership.is_active:
                invalid.append("recipient_tenant_membership_inactive")
            if scope_org_id:
                if org_state is None:
                    invalid.append("scope_organization_not_found")
                elif org_state != "active":
                    invalid.append("scope_organization_inactive")
                if delegator_id and delegator_org_active is False:
                    invalid.append("delegator_not_member_of_scope_organization")
                if recipient_id and recipient_org_active is False:
                    invalid.append("recipient_not_member_of_scope_organization")
            if unit_id and scope.scope_type == "unit":
                if unit_state is None:
                    invalid.append("scope_unit_not_found")
                elif unit_state != "active":
                    invalid.append("scope_unit_inactive")
        if invalid:
            classification = INVALID_SOURCE
            reasons.extend(invalid)
        elif scope is not None and scope.scope_type == "self":
            classification = AMBIGUOUS
            reasons.append("self_scope_not_mappable")
        elif (
            scope is not None
            and scope.scope_type == "unit"
            and scope.unit_id
            and scope.unit.organization_id != scope.organization_id
        ):
            classification = AMBIGUOUS
            reasons.append("unit_scope_organization_inconsistent")
        # tenant-scoped source assignments are valid for conversion
        elif not permission_codes:
            classification = UNSAFE_PERMISSION_SET
            reasons.append("empty_permission_bundle")
        elif any(
            code not in permissions or permissions[code].is_platform
            for code in permission_codes
        ):
            classification = UNSAFE_PERMISSION_SET
            reasons.append("unknown_or_platform_permission_in_bundle")
        elif any(permissions[code].is_sensitive for code in permission_codes):
            classification = VALID_REQUIRES_GOVERNANCE
            reasons.append("contains_sensitive_permissions_requires_tier2")
        else:
            classification = VALID
        if classification in (VALID, VALID_REQUIRES_GOVERNANCE) and not_yet_effective:
            reasons.append("not_yet_effective")
    if classification != REVOKED:
        if open_ended:
            reasons.append("open_ended_expiry")
        if exceeds_max:
            reasons.append("window_exceeds_90_days")

    if classification in (VALID, VALID_REQUIRES_GOVERNANCE):
        conversion_blockers: list[str] = []
        if open_ended:
            conversion_blockers.append("open_ended_expiry")
        if exceeds_max:
            conversion_blockers.append("window_exceeds_90_days")
        if not_yet_effective:
            conversion_blockers.append("not_yet_effective")
    else:
        conversion_blockers = [classification]

    evidence = {
        "delegator_tenant_membership_active": (
            bool(delegator_membership.is_active)
            if delegator_membership is not None
            else None
        ),
        "recipient_tenant_membership_active": (
            bool(recipient_membership.is_active)
            if recipient_membership is not None
            else None
        ),
        "delegator_organization_membership_active": delegator_org_active,
        "recipient_organization_membership_active": recipient_org_active,
        "organization_status": org_state,
        "unit_status": unit_state,
    }
    fingerprint_data = {
        "legacy_id": str(delegation.id),
        "tenant_id": str(delegation.tenant_id),
        "status": delegation.status,
        "effective_from": _iso(delegation.effective_from),
        "effective_to": _iso(delegation.effective_to),
        "created_at": _iso(delegation.created_at),
        "updated_at": _iso(delegation.updated_at),
        "from_assignment_id": str(source.id) if source else None,
        "to_membership_id": (
            str(recipient_membership.id) if recipient_membership else None
        ),
        "delegator_user_id": str(delegator_id) if delegator_id else None,
        "recipient_user_id": str(recipient_id) if recipient_id else None,
        "delegator_membership_id": (
            str(delegator_membership.id) if delegator_membership else None
        ),
        "recipient_membership_id": (
            str(recipient_membership.id) if recipient_membership else None
        ),
        "source_assignment": (
            {
                "id": str(source.id),
                "status": source.status,
                "version": source.version,
                "effective_from": _iso(source.effective_from),
                "effective_to": _iso(source.effective_to),
                "membership_id": str(source.membership_id),
            }
            if source
            else None
        ),
        "role": (
            {
                "id": str(role.id),
                "code": role.code,
                "status": role.status,
                "organization_id": str(role.organization_id) if role.organization_id else None,
            }
            if role
            else None
        ),
        "permission_codes": permission_codes,
        "scope": {
            "scope_type": scope.scope_type if scope else None,
            "organization_id": scope_org_id,
            "unit_id": unit_id,
        },
        "evidence": evidence,
    }
    result = {
        "legacy_id": str(delegation.id),
        "classification": classification,
        "reasons": reasons,
        "conversion_blockers": conversion_blockers,
        "fingerprint": legacy_record_fingerprint(fingerprint_data),
        "tenant_id": str(delegation.tenant_id),
        "delegator_user_id": str(delegator_id) if delegator_id else None,
        "recipient_user_id": str(recipient_id) if recipient_id else None,
        "delegator_membership_id": (
            str(delegator_membership.id) if delegator_membership else None
        ),
        "recipient_membership_id": (
            str(recipient_membership.id) if recipient_membership else None
        ),
        "source_assignment_id": str(source.id) if source else None,
        "source_assignment_status": source.status if source else None,
        "source_assignment_version": source.version if source else None,
        "source_role_id": str(role.id) if role else None,
        "source_role_code": role.code if role else None,
        "source_role_status": role.status if role else None,
        "permission_codes": permission_codes,
        "contains_sensitive_permissions": any(
            code in permissions and permissions[code].is_sensitive
            for code in permission_codes
        ),
        "scope": fingerprint_data["scope"],
        "membership_evidence": evidence,
        "expiry_evidence": {
            "open_ended": open_ended,
            "window_days": window_days,
            "exceeds_90_day_maximum": exceeds_max,
            "not_yet_effective": not_yet_effective,
        },
        "status": delegation.status,
        "effective_from": _iso(delegation.effective_from),
        "effective_to": _iso(delegation.effective_to),
        "created_at": _iso(delegation.created_at),
        "legacy_updated_at": _iso(delegation.updated_at),
    }
    if include_fingerprint_payload:
        result["fingerprint_payload"] = fingerprint_data
    return result
