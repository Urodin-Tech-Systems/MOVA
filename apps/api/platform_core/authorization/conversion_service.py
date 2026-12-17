"""
D3.6b S1/S2 conversion preparation, linkage and lifecycle service.

S1 prepares provenance and links an exact delegator-created grant. S2
adds service-only atomic activation/closure: the grant, conversion and
legacy authority transition together, with durable completion/closure
and legacy-revocation evidence. No conversion API, CLI, operator UI,
notification dispatcher or scheduler is added in this slice.

Attestation (R11 re-preparation): reprep_attestation_* fields are
evidence metadata only -- attestor identity, timestamp, and the SHA-256
binding to the exact re-prepared fingerprint payload. No cryptographic
signature is produced or verified by this system.

Lock ordering (canonical subset; see ADR-030 technical direction):
governance activation/closure locks GovernanceChange -> Grant ->
Conversion -> Legacy; non-governance lifecycle locks Grant ->
Conversion -> Legacy. Link locks Grant -> Conversion -> Legacy.
Preparation locks the legacy row (re-preparation may first lock its
active conversion); a transaction that locks legacy first never later
row-locks a conversion.


"""

from __future__ import annotations

import hashlib
import json

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.audit.service import record_audit_event
from platform_core.authorization import delegation_service
from platform_core.authorization.governance import sensitive_codes
from platform_core.authorization.legacy_inventory import (
    VALID,
    VALID_REQUIRES_GOVERNANCE,
    classify_one_legacy_delegation,
)
from platform_core.authorization.models import (
    Delegation,
    DelegationConversion,
    DelegationGrant,
    RoleAssignment,
)
from platform_core.authorization.services import evaluate_authorization
from platform_core.events.service import enqueue_event
from platform_core.identity.models import TenantMembership
from platform_core.organizations.models import Organization
from platform_core.tenants.context import tenant_context

MANAGE_PERMISSION = "authorization.delegation.manage"
AGGREGATE_TYPE = "delegation_conversion"


class ConversionError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _err(code, message, status=400):
    return ConversionError(code, message, status)


def snapshot_sha256(payload: dict) -> str:
    """SHA-256 binding an R11 attestation to the exact snapshot payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def serialize_conversion(conv: DelegationConversion) -> dict:
    return {
        "id": str(conv.id),
        "tenant_id": str(conv.tenant_id),
        "organization_id": str(conv.organization_id) if conv.organization_id else None,
        "legacy_delegation_id": str(conv.legacy_delegation_id),
        "resulting_grant_id": str(conv.resulting_grant_id) if conv.resulting_grant_id else None,
        "source_assignment_id": str(conv.source_assignment_id)
        if conv.source_assignment_id
        else None,
        "scope_id": str(conv.scope_id) if conv.scope_id else None,
        "status": conv.status,
        "classification": conv.classification,
        "conversion_blockers": conv.conversion_blockers,
        "fingerprint": conv.fingerprint,
        "permission_codes": conv.permission_codes,
        "prepared_snapshot": conv.prepared_snapshot,
        "prepared_by_id": str(conv.prepared_by_id),
        "reprep_attestation_by_id": (
            str(conv.reprep_attestation_by_id) if conv.reprep_attestation_by_id else None
        ),
        "reprep_attested_at": conv.reprep_attested_at.isoformat()
        if conv.reprep_attested_at
        else None,
        "reprep_snapshot_sha256": conv.reprep_snapshot_sha256 or None,
        "linked_by_id": str(conv.linked_by_id) if conv.linked_by_id else None,
        "linked_at": conv.linked_at.isoformat() if conv.linked_at else None,
        "completed_by_id": str(conv.completed_by_id) if conv.completed_by_id else None,
        "completed_at": conv.completed_at.isoformat() if conv.completed_at else None,
        "completion_kind": conv.completion_kind,
        "closed_by_id": str(conv.closed_by_id) if conv.closed_by_id else None,
        "closed_at": conv.closed_at.isoformat() if conv.closed_at else None,
        "legacy_revoked_by_id": (
            str(conv.legacy_revoked_by_id) if conv.legacy_revoked_by_id else None
        ),
        "legacy_revoked_at": (
            conv.legacy_revoked_at.isoformat() if conv.legacy_revoked_at else None
        ),
        "last_activation_blocker": conv.last_activation_blocker,
        "last_blocked_fingerprint": conv.last_blocked_fingerprint,
        "last_blocked_grant_version": conv.last_blocked_grant_version,
        "correlation_id": conv.correlation_id,
        "status_reason": conv.status_reason,
        "version": conv.version,
        "created_at": conv.created_at.isoformat() if conv.created_at else None,
        "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
    }


def _direct_manage(actor, tenant, organization=None) -> bool:
    """Direct-only delegation.manage (delegated authority excluded, Q2)."""
    membership = TenantMembership.objects.filter(tenant=tenant, user=actor, is_active=True).first()
    if membership is None:
        return False
    org_membership = None
    if organization is not None:
        from platform_core.authorization.services import organization_membership_for

        org_membership = organization_membership_for(
            user=actor, tenant=tenant, organization=organization
        )
        if org_membership is None:
            return False
    return evaluate_authorization(
        user=actor,
        permission_code=MANAGE_PERMISSION,
        tenant=tenant,
        organization=organization,
        membership=membership,
        organization_membership=org_membership,
        include_delegation=False,
    ).allowed


def _audit_and_outbox(conv, actor, action, before, after, event_type, payload, correlation_id=""):
    # Conversion events are always direct: explicit NULL attribution keeps
    # the AuditEvent XOR constraint untouched; provenance linkage lives
    # on the DelegationConversion row itself.
    record_audit_event(
        tenant=conv.tenant,
        actor=actor,
        action=action,
        target_type=AGGREGATE_TYPE,
        target_id=str(conv.id),
        before=before,
        after=after,
        correlation_id=correlation_id,
        source="delegation_conversion",
        acting_for_user_id=None,
        delegation_id=None,
        delegation_grant_id=None,
    )
    enqueue_event(
        tenant=conv.tenant,
        event_type=event_type,
        aggregate_type=AGGREGATE_TYPE,
        aggregate_id=str(conv.id),
        payload=payload,
        correlation_id=correlation_id,
    )


def _probe_org_id(tenant, legacy_delegation_id):
    """Resolve source-scope organization in a tenant-only context.

    Returns (organization_id_or_None, legacy_exists). An RLS-invisible
    source assignment yields org None here; classification inside the
    tenant context will then mark the record invalid_source.
    """
    with tenant_context(tenant.id):
        legacy = (
            Delegation.objects.filter(tenant=tenant, id=legacy_delegation_id)
            .select_related("from_assignment__scope")
            .first()
        )
        if legacy is None:
            return None, False
        try:
            scope = legacy.from_assignment.scope
        except ObjectDoesNotExist:
            return None, True
        return (str(scope.organization_id) if scope.organization_id else None), True


def _build_snapshot(record: dict, source_assignment) -> dict:
    return {
        "legacy_delegation_id": record["legacy_id"],
        "tenant_id": record["tenant_id"],
        "classification": record["classification"],
        "contains_sensitive_permissions": record["contains_sensitive_permissions"],
        "permission_codes": record["permission_codes"],
        "effective_from": record["effective_from"],
        "effective_to": record["effective_to"],
        "source_assignment_id": record["source_assignment_id"],
        "source_assignment_version": record["source_assignment_version"],
        "scope_id": str(source_assignment.scope_id) if source_assignment else None,
        "scope": record["scope"],
        "delegator_user_id": record["delegator_user_id"],
        "delegator_membership_id": record["delegator_membership_id"],
        "recipient_user_id": record["recipient_user_id"],
        "recipient_membership_id": record["recipient_membership_id"],
        "from_assignment_id": record["source_assignment_id"],
        "to_membership_id": record["recipient_membership_id"],
    }


def prepare_conversion(
    *,
    actor,
    tenant,
    legacy_delegation_id,
    expected_fingerprint: str,
    organization_id=None,
    correlation_id: str = "",
    reprep_attestation_by=None,
    reprep_attested_at=None,
    reprep_snapshot_sha256: str = "",
):
    """Prepare (or idempotently return) the active conversion for a legacy
    record. See module docstring for the attestation contract.

    ``organization_id`` is the explicit per-organization context
    (inventory-style) required for organization-bound records: under
    FORCE RLS their source assignment is invisible in a tenant-only
    context, so without it the record fail-closes as invalid_source.
    The supplied organization is never trusted blindly — after
    classification the record's scope organization must equal it.
    """
    if organization_id:
        # Probe inside the supplied organization context: under FORCE
        # RLS the legacy row itself is existence-hidden elsewhere.
        with tenant_context(tenant.id, str(organization_id)):
            exists = Delegation.objects.filter(
                tenant=tenant, id=legacy_delegation_id
            ).exists()
        probed_org_id = str(organization_id)
    else:
        probed_org_id, exists = _probe_org_id(tenant, legacy_delegation_id)
    if not exists:
        raise _err("not_found", "Legacy delegation was not found in this tenant.", 404)
    org_id = str(organization_id) if organization_id else probed_org_id
    with tenant_context(tenant.id, org_id):
        organization = (
            Organization.objects.filter(id=org_id, tenant=tenant).first() if org_id else None
        )
        if not _direct_manage(actor, tenant, organization):
            raise _err(
                "forbidden",
                "Preparation requires direct delegation-management authority.",
                403,
            )
        with transaction.atomic():
            # Canonical order: existing active conversion before legacy
            # (only when one is discoverable; never lock a conversion
            # row after acquiring the legacy lock).
            discovered = (
                DelegationConversion.objects.filter(
                    tenant=tenant,
                    legacy_delegation_id=legacy_delegation_id,
                    status__in=[
                        DelegationConversion.Status.PREPARED,
                        DelegationConversion.Status.LINKED,
                    ],
                )
                .order_by("created_at", "id")
                .first()
            )
            if discovered is not None:
                locked_existing = (
                    DelegationConversion.objects.select_for_update()
                    .filter(id=discovered.id, tenant=tenant)
                    .first()
                )
                discovered = locked_existing
            legacy = (
                Delegation.objects.select_for_update()
                .filter(tenant=tenant, id=legacy_delegation_id)
                .first()
            )
            if legacy is None:
                raise _err("not_found", "Legacy delegation was not found in this tenant.", 404)
            # Authoritative active-row re-read after locks (READ COMMITTED
            # sees rows committed by the transaction we waited on).
            existing = (
                DelegationConversion.objects.filter(
                    tenant=tenant,
                    legacy_delegation_id=legacy_delegation_id,
                    status__in=[
                        DelegationConversion.Status.PREPARED,
                        DelegationConversion.Status.LINKED,
                    ],
                )
                .order_by("created_at", "id")
                .first()
            )
            latest_historical = (
                DelegationConversion.objects.filter(
                    tenant=tenant,
                    legacy_delegation_id=legacy_delegation_id,
                )
                .order_by("-created_at", "-id")
                .first()
            )
            record = classify_one_legacy_delegation(
                tenant_id=tenant.id,
                legacy_id=legacy_delegation_id,
                organization_id=org_id,
            )
            if organization_id:
                record_scope_org = (record.get("scope") or {}).get("organization_id")
                if str(record_scope_org or "") != str(organization_id):
                    raise _err(
                        "invalid_organization",
                        "Legacy record scope does not belong to the supplied organization.",
                        400,
                    )
            if (
                record["classification"] not in (VALID, VALID_REQUIRES_GOVERNANCE)
                or record["conversion_blockers"]
            ):
                raise _err(
                    "ineligible_for_conversion",
                    f"Legacy record class '{record['classification']}' with blockers "
                    f"{record['conversion_blockers']} cannot be prepared.",
                    409,
                )
            if record["fingerprint"] != expected_fingerprint:
                raise _err(
                    "fingerprint_drift",
                    "Legacy record changed since inventory; preparation aborted. "
                    "Re-preparation requires a new attested inventory snapshot (R11).",
                    409,
                )
            # Savepoint: a uniqueness race rolls back only this attempt,
            # never the outer transaction's lock acquisition.
            try:
                with transaction.atomic():
                    return _prepare_locked(
                        actor=actor,
                        tenant=tenant,
                        organization=organization,
                        legacy=legacy,
                        record=record,
                        existing=existing,
                        latest_historical=latest_historical,
                        correlation_id=correlation_id,
                        reprep_attestation_by=reprep_attestation_by,
                        reprep_attested_at=reprep_attested_at,
                        reprep_snapshot_sha256=reprep_snapshot_sha256,
                    )
            except IntegrityError:
                # Concurrent preparation won the partial-unique race.
                winner = (
                    DelegationConversion.objects.filter(
                        tenant=tenant,
                        legacy_delegation_id=legacy_delegation_id,
                        status__in=[
                            DelegationConversion.Status.PREPARED,
                            DelegationConversion.Status.LINKED,
                        ],
                    )
                    .order_by("created_at", "id")
                    .first()
                )
                if winner is not None and winner.fingerprint == record["fingerprint"]:
                    return serialize_conversion(winner)
                raise _err(
                    "version_conflict",
                    "A conflicting conversion preparation already exists for this record.",
                    409,
                ) from None


def _prepare_locked(
    *,
    actor,
    tenant,
    organization,
    legacy,
    record,
    existing,
    latest_historical,
    correlation_id,
    reprep_attestation_by,
    reprep_attested_at,
    reprep_snapshot_sha256,
):
    if existing is not None and existing.fingerprint == record["fingerprint"]:
        return serialize_conversion(existing)
    attestation_fields = {}
    if existing is not None:
        # Fingerprint drift on an existing preparation (R11).
        if existing.status != DelegationConversion.Status.PREPARED:
            raise _err(
                "fingerprint_drift",
                "Linked conversion's legacy record has drifted; manual disposition required.",
                409,
            )
        expected_sha = snapshot_sha256(record["fingerprint_payload"])
        if (
            reprep_attestation_by is None
            or reprep_attested_at is None
            or not reprep_snapshot_sha256
        ):
            raise _err(
                "attestation_required",
                "Re-preparation after drift requires approver attestation metadata.",
                409,
            )
        if reprep_snapshot_sha256 != expected_sha:
            raise _err(
                "attestation_mismatch",
                "Attestation snapshot hash does not bind to the exact re-prepared snapshot.",
                409,
            )
        if str(reprep_attestation_by.id) == str(actor.id):
            raise _err("attestation_forbidden", "Attestor must differ from the operator.", 403)
        if not _direct_manage(reprep_attestation_by, tenant, organization):
            raise _err(
                "attestation_forbidden",
                "Attestor must hold direct delegation-management authority.",
                403,
            )
        attestation_fields = {
            "reprep_attestation_by": reprep_attestation_by,
            "reprep_attested_at": reprep_attested_at,
            "reprep_snapshot_sha256": reprep_snapshot_sha256,
        }
        before = serialize_conversion(existing)
        existing.status = DelegationConversion.Status.ABORTED
        existing.status_reason = "superseded_after_fingerprint_drift"
        existing.version += 1
        existing.save(update_fields=["status", "status_reason", "version", "updated_at"])
        after = serialize_conversion(existing)
        _audit_and_outbox(
            existing,
            actor,
            "authorization.delegation_conversion.abort",
            before,
            after,
            "authorization.delegation_conversion.aborted",
            {
                "conversion_id": str(existing.id),
                "legacy_delegation_id": str(legacy.id),
                "fingerprint": existing.fingerprint,
                "new_fingerprint": record["fingerprint"],
                "superseded_by_snapshot_sha256": reprep_snapshot_sha256,
                "reprep_attestation_by_id": str(reprep_attestation_by.id),
                "reprep_attested_at": reprep_attested_at.isoformat(),
                "correlation_id": correlation_id,
            },
            correlation_id,
        )
    elif (
        latest_historical is not None
        and latest_historical.fingerprint != record["fingerprint"]
    ):
        # R11 also applies after a prior conversion has been closed or
        # aborted. Keep that historical fingerprint intact and require a
        # fresh, independent attestation before preparing a replacement.
        expected_sha = snapshot_sha256(record["fingerprint_payload"])
        if (
            reprep_attestation_by is None
            or reprep_attested_at is None
            or not reprep_snapshot_sha256
        ):
            raise _err(
                "attestation_required",
                "Re-preparation after historical fingerprint drift requires approver attestation.",
                409,
            )
        if reprep_snapshot_sha256 != expected_sha:
            raise _err(
                "attestation_mismatch",
                "Attestation snapshot hash does not bind to the exact re-prepared snapshot.",
                409,
            )
        if str(reprep_attestation_by.id) == str(actor.id):
            raise _err("attestation_forbidden", "Attestor must differ from the operator.", 403)
        if not _direct_manage(reprep_attestation_by, tenant, organization):
            raise _err(
                "attestation_forbidden",
                "Attestor must hold direct delegation-management authority.",
                403,
            )
        attestation_fields = {
            "reprep_attestation_by": reprep_attestation_by,
            "reprep_attested_at": reprep_attested_at,
            "reprep_snapshot_sha256": reprep_snapshot_sha256,
        }
    source_assignment = RoleAssignment.objects.filter(
        id=record["source_assignment_id"], tenant=tenant
    ).first()
    conv = DelegationConversion(
        tenant=tenant,
        organization=organization,
        legacy_delegation=legacy,
        source_assignment=source_assignment,
        scope_id=source_assignment.scope_id if source_assignment else None,
        status=DelegationConversion.Status.PREPARED,
        classification=record["classification"],
        conversion_blockers=record["conversion_blockers"],
        fingerprint=record["fingerprint"],
        fingerprint_payload=record["fingerprint_payload"],
        permission_codes=record["permission_codes"],
        prepared_snapshot=_build_snapshot(record, source_assignment),
        prepared_by=actor,
        correlation_id=correlation_id,
        **attestation_fields,
    )
    try:
        conv.full_clean()
    except ValidationError as exc:
        raise _err("validation_error", f"Conversion validation failed: {exc}", 400) from None
    conv.save()
    serialized = serialize_conversion(conv)
    _audit_and_outbox(
        conv,
        actor,
        "authorization.delegation_conversion.prepare",
        None,
        serialized,
        "authorization.delegation_conversion.prepared",
        {
            "conversion_id": str(conv.id),
            "legacy_delegation_id": str(legacy.id),
            "resulting_grant_id": None,
            "fingerprint": conv.fingerprint,
            "classification": conv.classification,
            "permission_codes": conv.permission_codes,
            "contains_sensitive_permissions": record["contains_sensitive_permissions"],
            "prior_conversion_id": (
                str(latest_historical.id) if latest_historical is not None else None
            ),
            "prior_fingerprint": (
                latest_historical.fingerprint if latest_historical is not None else None
            ),
            "reprep_attestation_by_id": (
                str(reprep_attestation_by.id) if reprep_attestation_by else None
            ),
            "reprep_attested_at": (
                reprep_attested_at.isoformat() if reprep_attested_at else None
            ),
            "reprep_snapshot_sha256": reprep_snapshot_sha256 or "",
            "correlation_id": correlation_id,
        },
        correlation_id,
    )
    return serialized


def _verify_creation_evidence(grant) -> None:
    """R1: prove from persisted rows that the delegator personally created
    this grant through the D3.5 creation path. Ambiguous or conflicting
    evidence fails closed."""
    if not (
        grant.created_by_id
        and grant.created_by_id == grant.delegator_id
        and grant.delegator_membership.user_id == grant.delegator_id
    ):
        raise _err(
            "manual_disposition_required",
            "Grant creator evidence does not prove delegator creation (R1).",
            409,
        )
    events = list(
        AuditEvent.objects.filter(
            tenant_id=grant.tenant_id,
            action="authorization.delegation_grant.create",
            target_type="delegation_grant",
            target_id=str(grant.id),
        )
    )
    if len(events) != 1:
        raise _err(
            "manual_disposition_required",
            "Creation audit evidence is missing or ambiguous (R1).",
            409,
        )
    event = events[0]
    if (
        event.actor_id != grant.created_by_id
        or event.acting_for_id is not None
        or event.delegation_id is not None
        or event.delegation_grant_id is not None
    ):
        raise _err(
            "manual_disposition_required",
            "Creation audit evidence conflicts with grant records (R1).",
            409,
        )


def _verify_sensitive_governance(grant, grant_codes) -> None:
    """Verify the actual GovernanceChange state and maker/checker
    relationship for sensitive linked grants. Fail closed otherwise."""
    from platform_core.authorization.models import GovernanceChange

    change = grant.governance_change
    if not sensitive_codes(grant_codes) and change is None:
        return
    if change is None:
        raise _err(
            "manual_disposition_required",
            "Sensitive grant has no governance proposal (Tier-2 required).",
            409,
        )
    if (
        change.change_type != GovernanceChange.ChangeType.DELEGATION_GRANT
        or str(change.target_id) != str(grant.id)
        or change.maker_id != grant.delegator_id
    ):
        raise _err(
            "manual_disposition_required",
            "Governance proposal does not match this grant/delegator.",
            409,
        )
    if change.status in (
        GovernanceChange.Status.REJECTED,
        GovernanceChange.Status.CANCELLED,
        GovernanceChange.Status.APPLY_FAILED,
    ):
        raise _err(
            "manual_disposition_required",
            f"Governance proposal is {change.status}; linkage refused.",
            409,
        )
    if change.status == GovernanceChange.Status.PENDING:
        if change.checker_id is not None or grant.governance_approved_at is not None:
            raise _err(
                "manual_disposition_required",
                "Pending governance proposal has inconsistent checker evidence.",
                409,
            )
        return
    if change.status in (
        GovernanceChange.Status.APPROVED,
        GovernanceChange.Status.APPLIED,
    ):
        if (
            change.checker_id is None
            or change.checker_id == change.maker_id
            or grant.governance_approved_by_id != change.checker_id
            or grant.governance_approved_at is None
        ):
            raise _err(
                "manual_disposition_required",
                "Approved governance evidence does not prove independent checker approval.",
                409,
            )
        return
    raise _err(
        "manual_disposition_required",
        f"Unknown governance state '{change.status}'.",
        409,
    )


def link_grant(
    *, actor, tenant, conversion_id, grant_id, organization_id=None, correlation_id: str = ""
):
    """Link a pending delegator-created grant to a prepared conversion.

    Lock order: DelegationGrant -> DelegationConversion -> legacy
    Delegation (canonical subset). Never activates the grant and never
    revokes legacy authority.

    ``organization_id`` is the explicit organization context required
    to reach organization-bound conversion rows under FORCE RLS (they
    are invisible in a tenant-only context under mova_app). It is
    verified against the conversion row's organization after the
    probe; a mismatch fail-closes without revealing other tenants.
    """
    with tenant_context(tenant.id):
        probe = DelegationConversion.objects.filter(id=conversion_id, tenant=tenant).first()
    if probe is None and organization_id:
        with tenant_context(tenant.id, str(organization_id)):
            probe = DelegationConversion.objects.filter(id=conversion_id, tenant=tenant).first()
    if probe is None:
        raise _err("not_found", "Conversion was not found in this tenant.", 404)
    org_id = str(probe.organization_id) if probe.organization_id else None
    if organization_id and str(organization_id) != str(org_id or ""):
        raise _err(
            "invalid_organization",
            "Conversion does not belong to the supplied organization.",
            400,
        )
    with tenant_context(tenant.id, org_id):
        organization = (
            Organization.objects.filter(id=org_id, tenant=tenant).first() if org_id else None
        )
        if not _direct_manage(actor, tenant, organization):
            raise _err(
                "forbidden",
                "Linkage requires direct delegation-management authority.",
                403,
            )
        with transaction.atomic():
            try:
                with transaction.atomic():  # savepoint for integrity handling
                    return _link_locked(
                        actor=actor,
                        tenant=tenant,
                        organization=organization,
                        conversion_id=conversion_id,
                        grant_id=grant_id,
                        correlation_id=correlation_id,
                    )
            except IntegrityError:
                raise _err(
                    "version_conflict",
                    "Conversion linkage conflicts with an existing linkage.",
                    409,
                ) from None


def _link_locked(*, actor, tenant, organization, conversion_id, grant_id, correlation_id):
    grant = delegation_service._locked(grant_id, tenant)
    if grant is None:
        raise _err("not_found", "Delegation grant was not found in this tenant.", 404)
    conv = (
        DelegationConversion.objects.select_for_update()
        .filter(id=conversion_id, tenant=tenant)
        .first()
    )
    if conv is None:
        raise _err("not_found", "Conversion was not found in this tenant.", 404)
    legacy = (
        Delegation.objects.select_for_update()
        .filter(id=conv.legacy_delegation_id, tenant=tenant)
        .first()
    )
    if legacy is None:
        raise _err("manual_disposition_required", "Legacy record is no longer readable.", 409)
    if conv.status == DelegationConversion.Status.LINKED:
        if conv.resulting_grant_id == grant.id:
            return serialize_conversion(conv)
        raise _err("version_conflict", "Conversion is already linked to a different grant.", 409)
    if conv.status != DelegationConversion.Status.PREPARED:
        raise _err(
            "manual_disposition_required", f"Conversion in state '{conv.status}' cannot link.", 409
        )
    if grant.status not in (grant.Status.PENDING, grant.Status.ACTIVE):
        raise _err(
            "manual_disposition_required",
            f"Only a pending or exact active grant can be linked (current: '{grant.status}').",
            409,
        )
    _verify_creation_evidence(grant)
    grant_codes = delegation_service._permission_codes(grant)
    _verify_sensitive_governance(grant, grant_codes)
    # Fingerprint must still match under the legacy lock (R11).
    org_id = str(organization.id) if organization else None
    record = classify_one_legacy_delegation(
        tenant_id=tenant.id, legacy_id=conv.legacy_delegation_id, organization_id=org_id
    )
    if record["fingerprint"] != conv.fingerprint:
        raise _err(
            "fingerprint_drift",
            "Legacy record drifted after preparation; linkage aborted.",
            409,
        )
    snap = conv.prepared_snapshot or {}
    mismatches = []
    if str(grant.delegator_id) != str(snap.get("delegator_user_id")):
        mismatches.append("delegator")
    if str(grant.delegator_membership_id) != str(snap.get("delegator_membership_id")):
        mismatches.append("delegator_membership")
    if str(grant.recipient_id) != str(snap.get("recipient_user_id")):
        mismatches.append("recipient")
    if str(grant.recipient_membership_id) != str(snap.get("recipient_membership_id")):
        mismatches.append("recipient_membership")
    if str(grant.source_assignment_id) != str(snap.get("source_assignment_id")):
        mismatches.append("source_assignment")
    if str(grant.organization_id or "") != str(conv.organization_id or ""):
        mismatches.append("organization")
    if str(grant.scope_id) != str(snap.get("scope_id")):
        mismatches.append("scope")
    if grant_codes != sorted(conv.permission_codes or []):
        mismatches.append("permission_codes")
    if grant.effective_from.isoformat() != snap.get("effective_from"):
        mismatches.append("effective_from")
    if grant.expires_at.isoformat() != snap.get("effective_to"):
        mismatches.append("expires_at")
    if not grant.acceptance_required:
        mismatches.append("acceptance_required")
    if mismatches:
        raise _err(
            "manual_disposition_required",
            f"Grant does not match prepared snapshot: {', '.join(mismatches)}.",
            409,
        )
    if not delegation_service._source_still_valid(grant, timezone.now()):
        raise _err(
            "manual_disposition_required",
            "Source authority is no longer valid for this grant.",
            409,
        )
    if grant.status == grant.Status.ACTIVE:
        if (
            not grant.accepted_at
            or grant.accepted_by_id != grant.recipient_id
            or (
                sensitive_codes(grant_codes)
                and not grant.governance_approved_at
            )
        ):
            raise _err(
                "manual_disposition_required",
                "Active grant lacks complete recipient/governance evidence.",
                409,
            )
        return complete_existing_active_locked(
            conv=conv, grant=grant, legacy=legacy,
            actor=actor, correlation_id=correlation_id,
        )
    before = serialize_conversion(conv)
    conv.resulting_grant = grant
    conv.status = DelegationConversion.Status.LINKED
    conv.linked_by = actor
    conv.linked_at = timezone.now()
    conv.version += 1
    try:
        conv.full_clean()
    except ValidationError as exc:
        raise _err("validation_error", f"Conversion validation failed: {exc}", 400) from None
    conv.save(
        update_fields=[
            "resulting_grant",
            "status",
            "linked_by",
            "linked_at",
            "version",
            "updated_at",
        ]
    )
    serialized = serialize_conversion(conv)
    _audit_and_outbox(
        conv,
        actor,
        "authorization.delegation_conversion.link",
        before,
        serialized,
        "authorization.delegation_conversion.linked",
        {
            "conversion_id": str(conv.id),
            "legacy_delegation_id": str(conv.legacy_delegation_id),
            "resulting_grant_id": str(grant.id),
            "resulting_grant_version": grant.version,
            "fingerprint": conv.fingerprint,
            "classification": conv.classification,
            "permission_codes": conv.permission_codes,
            "correlation_id": correlation_id,
        },
        correlation_id,
    )
    return serialized


# --- S2 conversion activation and closure -----------------------------------

def _locked_conversion_for_grant(grant):
    """Lock the linked provenance row after its grant (canonical S2 order)."""
    return (
        DelegationConversion.objects.select_for_update()
        .filter(
            tenant_id=grant.tenant_id,
            resulting_grant_id=grant.id,
            status=DelegationConversion.Status.LINKED,
        )
        .first()
    )


def close_conversion_locked(
    *, grant, actor, reason, grant_status, revoke_legacy, correlation_id=""
):
    """Close a linked conversion while the caller holds the grant lock.

    Lock order is grant -> conversion -> legacy. Governance callers must
    already hold GovernanceChange before entering this function.
    """
    conv = _locked_conversion_for_grant(grant)
    if conv is None:
        return None
    legacy = (
        Delegation.objects.select_for_update()
        .filter(id=conv.legacy_delegation_id, tenant_id=grant.tenant_id)
        .first()
    )
    if legacy is None or legacy.status != Delegation.Status.ACTIVE:
        raise _err(
            "manual_disposition_required",
            "Linked legacy authority is not active; closure requires manual disposition.",
            409,
        )
    if conv.status != DelegationConversion.Status.LINKED:
        raise _err("invalid_state", "Only a linked conversion can be closed.", 409)

    now = timezone.now()
    before_conv = serialize_conversion(conv)
    before_grant = delegation_service.serialize_grant(grant)

    conv.status = DelegationConversion.Status.CLOSED
    conv.closed_by = actor
    conv.closed_at = now
    conv.legacy_revoked_by = actor if revoke_legacy else None
    conv.legacy_revoked_at = now if revoke_legacy else None
    conv.status_reason = (reason or "Conversion closed.").strip()
    conv.version += 1
    conv.save(
        update_fields=[
            "status", "closed_by", "closed_at",
            "legacy_revoked_by", "legacy_revoked_at",
            "status_reason", "version", "updated_at",
        ]
    )

    grant.status = grant_status
    grant.status_reason = (reason or "Conversion closed.").strip()
    grant.version += 1
    update_fields = ["status", "status_reason", "version", "updated_at"]
    if grant_status == grant.Status.WITHDRAWN:
        grant.withdrawn_by = actor
        grant.withdrawn_at = now
        update_fields += ["withdrawn_by", "withdrawn_at"]
    elif grant_status == grant.Status.REVOKED:
        grant.revoked_by = actor
        grant.revoked_at = now
        update_fields += ["revoked_by", "revoked_at"]
    grant.save(update_fields=update_fields)

    if revoke_legacy:
        legacy.status = Delegation.Status.REVOKED
        legacy.revoked_by = actor
        legacy.revoked_at = now
        legacy.revocation_reason = (reason or "Legacy authority revoked.").strip()
        legacy.save(
            update_fields=[
                "status", "revoked_by", "revoked_at",
                "revocation_reason", "updated_at",
            ]
        )

    _audit_and_outbox(
        conv, actor, "authorization.delegation_conversion.close",
        before_conv, serialize_conversion(conv),
        "authorization.delegation_conversion.closed",
        {
            "conversion_id": str(conv.id),
            "legacy_delegation_id": str(legacy.id),
            "resulting_grant_id": str(grant.id),
            "grant_status": grant.status,
            "legacy_revoked": bool(revoke_legacy),
            "legacy_revoked_by_id": (
                str(conv.legacy_revoked_by_id) if conv.legacy_revoked_by_id else None
            ),
            "legacy_revoked_at": (
                conv.legacy_revoked_at.isoformat() if conv.legacy_revoked_at else None
            ),
            "reason": conv.status_reason,
        },
        correlation_id,
    )
    delegation_service._audit(
        grant, actor, f"authorization.delegation_grant.{grant_status}",
        before_grant, delegation_service.serialize_grant(grant),
        f"authorization.delegation_grant.{grant_status}", correlation_id,
    )
    return conv


def _record_activation_blocker(
    *, conv, grant, actor, blocker, observed_fingerprint, correlation_id=""
):
    if (
        conv.last_activation_blocker == blocker
        and conv.last_blocked_fingerprint == observed_fingerprint
        and conv.last_blocked_grant_version == grant.version
    ):
        return False

    before = serialize_conversion(conv)
    conv.last_activation_blocker = blocker
    conv.last_blocked_fingerprint = observed_fingerprint
    conv.last_blocked_grant_version = grant.version
    conv.version += 1
    conv.save(
        update_fields=[
            "last_activation_blocker",
            "last_blocked_fingerprint",
            "last_blocked_grant_version",
            "version",
            "updated_at",
        ]
    )
    _audit_and_outbox(
        conv,
        actor,
        "authorization.delegation_conversion.activation_blocked",
        before,
        serialize_conversion(conv),
        "authorization.delegation_conversion.activation_blocked",
        {
            "conversion_id": str(conv.id),
            "legacy_delegation_id": str(conv.legacy_delegation_id),
            "resulting_grant_id": str(grant.id),
            "blocker": blocker,
            "prepared_fingerprint": conv.fingerprint,
            "observed_fingerprint": observed_fingerprint,
            "grant_version": grant.version,
            "correlation_id": correlation_id,
        },
        correlation_id,
    )
    return False


def activate_conversion_locked(*, grant, actor, correlation_id=""):
    """Complete a linked conversion when all ordinary activation gates pass.

    The caller holds a transaction and the grant row lock. This function
    then locks conversion and legacy in the canonical order.
    """
    conv = _locked_conversion_for_grant(grant)
    if conv is None:
        return False
    legacy = (
        Delegation.objects.select_for_update()
        .filter(id=conv.legacy_delegation_id, tenant_id=grant.tenant_id)
        .first()
    )
    if legacy is None or legacy.status != Delegation.Status.ACTIVE:
        raise _err(
            "manual_disposition_required",
            "Linked legacy authority is not active; conversion requires review.",
            409,
        )
    now = timezone.now()
    if grant.expires_at and grant.expires_at <= now:
        close_conversion_locked(
            grant=grant, actor=actor,
            reason="Preserved grant window expired before conversion activation.",
            grant_status=grant.Status.EXPIRED,
            revoke_legacy=True,
            correlation_id=correlation_id,
        )
        return False
    codes = delegation_service._permission_codes(grant)
    blocker = delegation_service._activation_blocker(
        grant, codes, now, allow_conversion=True
    )
    if blocker is not None:
        return _record_activation_blocker(
            conv=conv,
            grant=grant,
            actor=actor,
            blocker=blocker,
            observed_fingerprint=conv.fingerprint,
            correlation_id=correlation_id,
        )

    org_id = str(conv.organization_id) if conv.organization_id else None
    record = classify_one_legacy_delegation(
        tenant_id=grant.tenant_id,
        legacy_id=legacy.id,
        organization_id=org_id,
    )
    if record["fingerprint"] != conv.fingerprint:
        # R11: never silently replace the prepared fingerprint. Keep the
        # original provenance immutable, persist the observed drift as a
        # blocker, and leave grant/legacy authority unchanged for manual
        # disposition or a separately attested re-preparation.
        return _record_activation_blocker(
            conv=conv,
            grant=grant,
            actor=actor,
            blocker="fingerprint_drift",
            observed_fingerprint=record["fingerprint"],
            correlation_id=correlation_id,
        )

    before_conv = serialize_conversion(conv)
    before_grant = delegation_service.serialize_grant(grant)
    grant.status = grant.Status.ACTIVE
    grant.version += 1
    grant.save(update_fields=["status", "version", "updated_at"])

    conv.status = DelegationConversion.Status.COMPLETED
    conv.completed_by = actor
    conv.completed_at = now
    conv.completion_kind = "activation"
    conv.legacy_revoked_by = actor
    conv.legacy_revoked_at = now
    conv.last_activation_blocker = ""
    conv.version += 1
    conv.save(
        update_fields=[
            "status", "completed_by", "completed_at", "completion_kind",
            "legacy_revoked_by", "legacy_revoked_at",
            "last_activation_blocker", "version", "updated_at",
        ]
    )

    legacy.status = Delegation.Status.REVOKED
    legacy.revoked_by = actor
    legacy.revoked_at = now
    legacy.revocation_reason = "Replaced atomically by DelegationGrant conversion."
    legacy.save(
        update_fields=[
            "status", "revoked_by", "revoked_at", "revocation_reason", "updated_at",
        ]
    )

    _audit_and_outbox(
        conv, actor, "authorization.delegation_conversion.complete",
        before_conv, serialize_conversion(conv),
        "authorization.delegation_conversion.completed",
        {
            "conversion_id": str(conv.id),
            "legacy_delegation_id": str(legacy.id),
            "resulting_grant_id": str(grant.id),
            "completion_kind": conv.completion_kind,
            "fingerprint": conv.fingerprint,
            "legacy_revoked_by_id": (
                str(conv.legacy_revoked_by_id) if conv.legacy_revoked_by_id else None
            ),
            "legacy_revoked_at": (
                conv.legacy_revoked_at.isoformat() if conv.legacy_revoked_at else None
            ),
        },
        correlation_id,
    )
    delegation_service._audit(
        grant, actor, "authorization.delegation_grant.activated",
        before_grant, delegation_service.serialize_grant(grant),
        "authorization.delegation_grant.activated", correlation_id,
    )
    return True


def complete_existing_active_locked(
    *, conv, grant, legacy, actor, correlation_id=""
):
    """R7: link an exact existing ACTIVE grant and revoke legacy atomically.

    The caller holds locks in grant -> conversion -> legacy order. No
    activation transition/audit is fabricated because the grant was
    already active before conversion.
    """
    if (
        conv.status != DelegationConversion.Status.PREPARED
        or grant.status != grant.Status.ACTIVE
        or legacy.status != Delegation.Status.ACTIVE
    ):
        raise _err("manual_disposition_required", "R7 linkage preconditions are not met.", 409)
    now = timezone.now()
    before = serialize_conversion(conv)
    conv.resulting_grant = grant
    conv.status = DelegationConversion.Status.COMPLETED
    conv.linked_by = actor
    conv.linked_at = now
    conv.completed_by = actor
    conv.completed_at = now
    conv.completion_kind = "link_existing_active"
    conv.legacy_revoked_by = actor
    conv.legacy_revoked_at = now
    conv.version += 1
    try:
        conv.full_clean()
    except ValidationError as exc:
        raise _err("validation_error", f"Conversion validation failed: {exc}", 400) from None
    conv.save(
        update_fields=[
            "resulting_grant", "status", "linked_by", "linked_at",
            "completed_by", "completed_at", "completion_kind",
            "legacy_revoked_by", "legacy_revoked_at",
            "version", "updated_at",
        ]
    )
    legacy.status = Delegation.Status.REVOKED
    legacy.revoked_by = actor
    legacy.revoked_at = now
    legacy.revocation_reason = "Replaced by an identical existing active DelegationGrant."
    legacy.save(
        update_fields=[
            "status", "revoked_by", "revoked_at", "revocation_reason", "updated_at",
        ]
    )
    _audit_and_outbox(
        conv, actor, "authorization.delegation_conversion.complete",
        before, serialize_conversion(conv),
        "authorization.delegation_conversion.completed",
        {
            "conversion_id": str(conv.id),
            "legacy_delegation_id": str(legacy.id),
            "resulting_grant_id": str(grant.id),
            "completion_kind": "link_existing_active",
            "fingerprint": conv.fingerprint,
            "legacy_revoked_by_id": (
                str(conv.legacy_revoked_by_id) if conv.legacy_revoked_by_id else None
            ),
            "legacy_revoked_at": (
                conv.legacy_revoked_at.isoformat() if conv.legacy_revoked_at else None
            ),
        },
        correlation_id,
    )
    return serialize_conversion(conv)


def close_rejected_governance_locked(*, change, actor):
    """R3: close a linked sensitive conversion on Tier-2 rejection.

    GovernanceChange must already be locked by the caller.
    """
    grant = delegation_service._locked(change.target_id, change.tenant)
    if grant is None:
        return None
    return close_conversion_locked(
        grant=grant, actor=actor,
        reason="Tier-2 governance rejected the sensitive conversion.",
        grant_status=grant.Status.REVOKED,
        revoke_legacy=True,
    )


def activate_conversion(
    *, actor, tenant, conversion_id, organization_id=None, correlation_id=""
):
    """Operator recovery primitive; intentionally not exposed through API/UI."""
    probe = None
    with tenant_context(tenant.id):
        probe = DelegationConversion.objects.filter(
            id=conversion_id, tenant=tenant
        ).first()
    if probe is None and organization_id:
        with tenant_context(tenant.id, str(organization_id)):
            probe = DelegationConversion.objects.filter(
                id=conversion_id, tenant=tenant
            ).first()
    if probe is None:
        raise _err("not_found", "Conversion was not found.", 404)
    org_id = str(probe.organization_id) if probe.organization_id else None
    if organization_id and str(organization_id) != str(org_id or ""):
        raise _err("invalid_organization", "Conversion organization mismatch.", 400)
    with tenant_context(tenant.id, org_id):
        organization = Organization.objects.filter(
            id=org_id, tenant=tenant
        ).first() if org_id else None
        if not _direct_manage(actor, tenant, organization):
            raise _err("forbidden", "Direct delegation-management authority required.", 403)
        with transaction.atomic():
            conv = DelegationConversion.objects.filter(
                id=conversion_id, tenant=tenant
            ).first()
            if conv is None or conv.resulting_grant_id is None:
                raise _err("invalid_state", "Conversion is not linked to a grant.", 409)
            grant = delegation_service._locked(conv.resulting_grant_id, tenant)
            if grant is None:
                raise _err("not_found", "Linked grant was not found.", 404)
            if conv.status == DelegationConversion.Status.COMPLETED:
                return serialize_conversion(conv)
            if conv.status != DelegationConversion.Status.LINKED:
                raise _err("invalid_state", "Only linked conversions can activate.", 409)
            activate_conversion_locked(
                grant=grant, actor=actor, correlation_id=correlation_id
            )
            conv.refresh_from_db()
            return serialize_conversion(conv)


def repropose_governance(
    *, actor, tenant, grant_id, organization_id=None
):
    """Recovery primitive to replace a cancelled/rejected governance proposal.

    The old GovernanceChange is locked before the grant (canonical governance
    lock order). Only the original delegator may re-propose; the migration
    operator cannot become the maker (R1).
    """
    from platform_core.authorization.governance import propose_change
    from platform_core.authorization.models import GovernanceChange

    with tenant_context(tenant.id):
        probe = DelegationGrant.objects.filter(id=grant_id, tenant=tenant).first()
    if probe is None and organization_id:
        with tenant_context(tenant.id, str(organization_id)):
            probe = DelegationGrant.objects.filter(id=grant_id, tenant=tenant).first()
    if probe is None:
        raise _err("not_found", "Grant was not found.", 404)
    org_id = str(probe.organization_id) if probe.organization_id else None
    if organization_id and str(organization_id) != str(org_id or ""):
        raise _err("invalid_organization", "Grant organization mismatch.", 400)
    old_id = probe.governance_change_id
    if old_id is None:
        raise _err("invalid_state", "Grant has no governance proposal to recover.", 409)

    with tenant_context(tenant.id, org_id):
        organization = Organization.objects.filter(
            id=org_id, tenant=tenant
        ).first() if org_id else None
        with transaction.atomic():
            # GovernanceChange -> Grant is the required lock order for this
            # governance recovery path. The probe above is deliberately
            # non-locking and is revalidated after both locks are held.
            old = (
                GovernanceChange.objects.select_for_update()
                .filter(id=old_id, tenant=tenant)
                .first()
            )
            if old is None:
                raise _err("not_found", "Previous governance proposal was not found.", 404)
            grant = delegation_service._locked(grant_id, tenant)
            if grant is None:
                raise _err("not_found", "Grant was not found.", 404)
            if grant.governance_change_id != old.id:
                raise _err(
                    "version_conflict",
                    "Grant governance proposal changed concurrently.",
                    409,
                )
            if str(actor.id) != str(grant.delegator_id):
                raise _err(
                    "forbidden",
                    "Only the original delegator may re-propose governance.",
                    403,
                )
            if grant.status != DelegationGrant.Status.PENDING:
                raise _err("invalid_state", "Only pending grants can be re-proposed.", 409)
            if not delegation_service._source_still_valid(grant, timezone.now()):
                raise _err(
                    "privilege_escalation_blocked",
                    "The original delegator no longer holds the source authority.",
                    403,
                )
            if old.status not in (
                GovernanceChange.Status.CANCELLED,
                GovernanceChange.Status.REJECTED,
                GovernanceChange.Status.APPLY_FAILED,
            ):
                raise _err(
                    "invalid_state",
                    "Existing governance proposal is not recoverable.",
                    409,
                )
            codes = delegation_service._permission_codes(grant)
            if not sensitive_codes(codes):
                raise _err(
                    "invalid_state",
                    "Grant does not require Tier-2 governance.",
                    409,
                )
            before = delegation_service.serialize_grant(grant)
            next_version = grant.version + 1
            snapshot = {
                "grant_id": str(grant.id),
                "delegator_id": str(grant.delegator_id),
                "recipient_id": str(grant.recipient_id),
                "source_assignment_id": str(grant.source_assignment_id),
                "scope_id": str(grant.scope_id),
                "permission_codes": codes,
                "sensitive_permission_codes": sensitive_codes(codes),
                "organization_id": str(grant.organization_id) if grant.organization_id else None,
                "effective_from": grant.effective_from.isoformat(),
                "expires_at": grant.expires_at.isoformat(),
                "grant_version": next_version,
            }
            change = propose_change(
                tenant=tenant,
                organization=organization,
                change_type=GovernanceChange.ChangeType.DELEGATION_GRANT,
                target_type="delegation_grant",
                target_id=grant.id,
                before=None,
                after=snapshot,
                reason=grant.reason or "Re-proposed after prior governance disposition.",
                maker=actor,
                expected_version=next_version,
            )
            grant.governance_change = change
            grant.governance_approved_by = None
            grant.governance_approved_at = None
            grant.version = next_version
            grant.save(
                update_fields=[
                    "governance_change", "governance_approved_by",
                    "governance_approved_at", "version", "updated_at",
                ]
            )
            delegation_service._audit(
                grant,
                actor,
                "authorization.delegation_grant.governance_reproposed",
                before,
                delegation_service.serialize_grant(grant),
                "authorization.delegation_grant.governance_reproposed",
            )
            return delegation_service.serialize_grant(grant)
