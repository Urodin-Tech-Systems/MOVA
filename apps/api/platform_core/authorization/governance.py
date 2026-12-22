"""Minimal Tier-2 maker-checker governance for D2 (ADR-034).

Not a workflow engine (ADR-032/D4 owns workflows). A GovernanceChange
captures before/after state, an impact-preview snapshot, reason, maker,
effective date and expected target version. Approval re-validates the
checker's authority and anti-escalation rights and the target version;
stale changes fail safely (HTTP 409 at the API) and are preserved in
``apply_failed`` -- never partially applied, never last-write-wins.
Revocation/suspension never route through here (always Tier-1).
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from platform_core.authorization.models import (
    GovernanceChange,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.authorization.registry import PERMISSIONS
from platform_core.authorization.services import (
    boundary_path_ids,
    evaluate_authorization,
    grantable_permission_codes,
    organization_membership_for,
)
from platform_core.identity.models import TenantMembership
from platform_core.organizations.models import OrganizationalUnit
from platform_core.organizations.structure_service import ancestor_ids, subtree_ids

MANAGE_PERMISSION_BY_TYPE = {
    GovernanceChange.ChangeType.ROLE_CREATE: "authorization.role.manage",
    GovernanceChange.ChangeType.ROLE_PERMISSIONS: "authorization.role.manage",
    GovernanceChange.ChangeType.SENSITIVE_BOUNDARY: "organization.structure.manage",
    GovernanceChange.ChangeType.ASSIGNMENT_CREATE: "authorization.assignment.manage",
    GovernanceChange.ChangeType.DELEGATION_GRANT: "authorization.delegation.manage",
    GovernanceChange.ChangeType.WORKFLOW_PUBLISH: "workflow.definition.manage",
    GovernanceChange.ChangeType.WORKFLOW_ACTIVATE: "workflow.definition.manage",
}


class GovernanceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def sensitive_codes(codes) -> list[str]:
    return sorted(c for c in codes if PERMISSIONS.get(c) and PERMISSIONS[c].is_sensitive)


def _user_briefs(memberships) -> list[dict]:
    out = []
    seen = set()
    for m in memberships:
        if str(m.user_id) in seen:
            continue
        seen.add(str(m.user_id))
        out.append({"user_id": str(m.user_id), "email": m.user.email})
    return out


def build_preview(*, change_type, before, after, tenant) -> dict:
    before = before or {}
    after = after or {}
    if change_type in {
        GovernanceChange.ChangeType.WORKFLOW_PUBLISH,
        GovernanceChange.ChangeType.WORKFLOW_ACTIVATE,
    }:
        from platform_core.workflow.models import WorkflowVersion

        version = (
            WorkflowVersion.objects.select_related("definition")
            .filter(
                id=after.get("version_id"),
                tenant=tenant,
                organization_id=after.get("organization_id"),
            )
            .first()
        )
        if version is None:
            return {"workflow_version": None, "in_flight_instances_affected": 0}
        active = (
            WorkflowVersion.objects.filter(
                definition=version.definition, status=WorkflowVersion.Status.ACTIVE
            )
            .exclude(pk=version.pk)
            .first()
        )
        return {
            "workflow_definition": {
                "id": str(version.definition_id),
                "code": version.definition.code,
                "domain": version.definition.domain,
                "transaction_type": version.definition.transaction_type,
                "name": version.definition.name,
            },
            "workflow_version": {
                "id": str(version.id),
                "sequence": version.sequence,
                "current_status": version.status,
                "proposed_status": (
                    "published"
                    if change_type == GovernanceChange.ChangeType.WORKFLOW_PUBLISH
                    else "active"
                ),
            },
            "active_version_replaced": str(active.id) if active else None,
            "in_flight_instances_affected": 0,
            "simulation": after.get("simulation_evidence") or {},
        }
    if change_type == GovernanceChange.ChangeType.ROLE_PERMISSIONS:
        old = set(before.get("permission_codes") or [])
        new = set(after.get("permission_codes") or [])
        assignments = list(
            RoleAssignment.objects.filter(
                tenant=tenant,
                role_id=after.get("role_id") or before.get("role_id"),
                status=RoleAssignment.Status.ACTIVE,
            ).select_related("membership__user")
        )
        return {
            "gained_permission_codes": sorted(new - old),
            "lost_permission_codes": sorted(old - new),
            "gained_sensitive_codes": sensitive_codes(new - old),
            "affected_assignment_ids": [str(a.id) for a in assignments],
            "affected_users": _user_briefs([a.membership for a in assignments]),
        }
    if change_type == GovernanceChange.ChangeType.ROLE_CREATE:
        codes = list(after.get("permission_codes") or [])
        return {
            "gained_permission_codes": sorted(codes),
            "gained_sensitive_codes": sensitive_codes(codes),
            "affected_assignment_ids": [],
            "affected_users": [],
        }
    if change_type == GovernanceChange.ChangeType.SENSITIVE_BOUNDARY:
        unit = OrganizationalUnit.objects.filter(id=after.get("unit_id")).first()
        if unit is None:
            return {"affected_assignment_ids": [], "affected_users": []}
        now = timezone.now()
        chain = [str(unit.id)] + [str(a) for a in ancestor_ids(unit.id, unit.organization_id, now)]
        assignments = list(
            RoleAssignment.objects.filter(
                tenant=tenant,
                status=RoleAssignment.Status.ACTIVE,
                scope__scope_type="unit",
                scope__unit_id__in=chain,
            )
            .select_related("membership__user", "role", "scope")
            .prefetch_related("role__role_permissions__permission")
        )
        affected_codes = sorted(
            {
                rp.permission.code
                for a in assignments
                for rp in a.role.role_permissions.all()
                if PERMISSIONS.get(rp.permission.code)
                and PERMISSIONS[rp.permission.code].is_sensitive
            }
        )
        enabling = bool(after.get("sensitive_boundary"))
        return {
            "direction": "enable" if enabling else "disable",
            "descendant_unit_ids": sorted(subtree_ids(unit.id, unit.organization_id, now)),
            "affected_assignment_ids": [str(a.id) for a in assignments],
            "affected_users": _user_briefs([a.membership for a in assignments]),
            "lost_permission_codes" if enabling else "gained_permission_codes": affected_codes,
            "path_unit_ids": chain,
        }
    if change_type == GovernanceChange.ChangeType.ASSIGNMENT_CREATE:
        role = (
            Role.objects.filter(id=after.get("role_id"))
            .prefetch_related("role_permissions__permission")
            .first()
        )
        membership = (
            TenantMembership.objects.filter(id=after.get("membership_id"))
            .select_related("user")
            .first()
        )
        codes = sorted(rp.permission.code for rp in role.role_permissions.all()) if role else []
        return {
            "gained_permission_codes": codes,
            "gained_sensitive_codes": sensitive_codes(codes),
            "affected_assignment_ids": [],
            "affected_users": (
                [{"user_id": str(membership.user_id), "email": membership.user.email}]
                if membership
                else []
            ),
        }
    if change_type == GovernanceChange.ChangeType.DELEGATION_GRANT:
        codes = list(after.get("permission_codes") or [])
        recipient = (
            TenantMembership.objects.filter(id=after.get("recipient_id"), tenant=tenant)
            .select_related("user")
            .first()
        )
        # recipient_id in the snapshot is a user id; fall back to user lookup.
        users = []
        if recipient is not None:
            users = [{"user_id": str(recipient.user_id), "email": recipient.user.email}]
        elif after.get("recipient_id"):
            from platform_core.identity.models import User

            recipient_user = User.objects.filter(id=after.get("recipient_id")).first()
            if recipient_user is not None:
                users = [{"user_id": str(recipient_user.id), "email": recipient_user.email}]
        return {
            "gained_permission_codes": sorted(codes),
            "gained_sensitive_codes": sensitive_codes(codes),
            "affected_assignment_ids": (
                [after["source_assignment_id"]] if after.get("source_assignment_id") else []
            ),
            "affected_users": users,
        }
    return {}


def boundary_snapshot(unit, now=None) -> list[dict]:
    """Ancestor-or-self boundary flags at this instant (audit evidence)."""
    now = now or timezone.now()
    chain = [str(unit.id)] + [str(a) for a in ancestor_ids(unit.id, unit.organization_id, now)]
    units = {str(u.id): u for u in OrganizationalUnit.objects.filter(id__in=chain)}
    return [
        {
            "unit_id": uid,
            "code": units[uid].code if uid in units else None,
            "sensitive_boundary": bool(units[uid].sensitive_boundary) if uid in units else False,
        }
        for uid in chain
    ]


def serialize_change(change: GovernanceChange) -> dict:
    return {
        "id": str(change.id),
        "change_type": change.change_type,
        "target_type": change.target_type,
        "target_id": change.target_id or None,
        "organization_id": str(change.organization_id) if change.organization_id else None,
        "before": change.before,
        "after": change.after,
        "preview": change.preview,
        "reason": change.reason,
        "maker_id": str(change.maker_id),
        "checker_id": str(change.checker_id) if change.checker_id else None,
        "status": change.status,
        "effective_at": change.effective_at.isoformat() if change.effective_at else None,
        "expected_version": change.expected_version,
        "version": change.version,
        "failure_reason": change.failure_reason,
        "decided_at": change.decided_at.isoformat() if change.decided_at else None,
        "applied_at": change.applied_at.isoformat() if change.applied_at else None,
        "created_at": change.created_at.isoformat() if change.created_at else None,
    }


def propose_change(
    *,
    tenant,
    organization,
    change_type,
    target_type,
    target_id,
    before,
    after,
    reason,
    maker,
    effective_at=None,
    expected_version=None,
) -> GovernanceChange:
    preview = build_preview(change_type=change_type, before=before, after=after, tenant=tenant)
    return GovernanceChange.objects.create(
        tenant=tenant,
        organization=organization,
        change_type=change_type,
        target_type=target_type,
        target_id=str(target_id or ""),
        before=before,
        after=after,
        preview=preview,
        reason=reason,
        maker=maker,
        effective_at=effective_at,
        expected_version=expected_version,
    )


def _actor_memberships(user, tenant, organization):
    membership = TenantMembership.objects.filter(user=user, tenant=tenant, is_active=True).first()
    org_membership = (
        organization_membership_for(user=user, tenant=tenant, organization=organization)
        if organization is not None
        else None
    )
    return membership, org_membership


def checker_authorized(change, actor, target_unit=None) -> bool:
    # D3.1: a Tier-2 checker must hold the manage permission directly;
    # legacy delegation-derived grants never confer checker authority.
    code = MANAGE_PERMISSION_BY_TYPE.get(change.change_type, "")
    if not code:
        return False
    organization = change.organization
    membership, org_membership = _actor_memberships(actor, change.tenant, organization)
    return evaluate_authorization(
        user=actor,
        permission_code=code,
        tenant=change.tenant,
        organization=organization,
        membership=membership,
        organization_membership=org_membership,
        target_unit=target_unit,
        include_delegation=False,
    ).allowed


def _audit_and_outbox(
    change, actor, action, before, after, event_type, aggregate_type, aggregate_id, payload
):
    from platform_core.audit.service import record_audit_event
    from platform_core.events.service import enqueue_event

    record_audit_event(
        tenant=change.tenant,
        actor=actor,
        action=action,
        target_type=aggregate_type,
        target_id=aggregate_id,
        before=before,
        after=after,
        source="governance",
        # Governance authority is verified direct-only (D3.1: checker and
        # grantable checks pass include_delegation=False), so governance
        # audit events are always direct, never delegated.
        acting_for_user_id=None,
        delegation_id=None,
        delegation_grant_id=None,
    )
    enqueue_event(
        tenant=change.tenant,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
    )


def _role_dict(role) -> dict:
    permissions = RolePermission.objects.filter(role=role).select_related("permission")
    return {
        "id": str(role.id),
        "code": role.code,
        "name": role.name,
        "description": role.description,
        "status": role.status,
        "is_system": role.is_system,
        "organization_id": str(role.organization_id) if role.organization_id else None,
        "version": role.version,
        "permission_codes": sorted(rp.permission.code for rp in permissions),
    }


def _grantable_for(actor, tenant, organization, codes, target_unit=None) -> bool:
    membership, _ = _actor_memberships(actor, tenant, organization)
    if membership is None:
        return False
    grantable = grantable_permission_codes(
        user=actor,
        tenant=tenant,
        membership=membership,
        organization=organization,
        target_unit=target_unit,
    )
    return set(codes).issubset(grantable)


def apply_change(change: GovernanceChange, actor) -> dict:
    """Apply an approved change transactionally. Raises GovernanceError."""
    from platform_core.authorization.bootstrap import ensure_scope

    after = change.after or {}
    with transaction.atomic():
        locked = GovernanceChange.objects.select_for_update().filter(id=change.id).first()
        if locked is None or locked.status != GovernanceChange.Status.APPROVED:
            raise GovernanceError("invalid_state", "Change is not approved.", 409)
        change = locked
        if change.change_type == GovernanceChange.ChangeType.ROLE_CREATE:
            organization = change.organization
            codes = sorted(set(after.get("permission_codes") or []))
            if not _grantable_for(actor, change.tenant, organization, codes):
                raise GovernanceError(
                    "privilege_escalation_blocked",
                    "Checker cannot grant all proposed permissions.",
                    403,
                )
            if Role.objects.filter(
                tenant=change.tenant, organization=organization, code=after.get("code")
            ).exists():
                raise GovernanceError("role_exists", "A role with this code already exists.", 409)
            role = Role.objects.create(
                tenant=change.tenant,
                organization=organization,
                code=after["code"],
                name=after["name"],
                description=after.get("description", ""),
            )
            permissions = list(Permission.objects.filter(code__in=codes))
            RolePermission.objects.bulk_create(
                [RolePermission(tenant=change.tenant, role=role, permission=p) for p in permissions]
            )
            result = _role_dict(role)
            _audit_and_outbox(
                change,
                actor,
                "authorization.role.create",
                None,
                {**result, "governance_change_id": str(change.id)},
                "authorization.role.created",
                "role",
                role.id,
                {**result, "governance_change_id": str(change.id)},
            )
            return result
        if change.change_type == GovernanceChange.ChangeType.ROLE_PERMISSIONS:
            role = Role.objects.select_for_update().filter(id=after.get("role_id")).first()
            if role is None or role.tenant_id != change.tenant_id:
                raise GovernanceError("not_found", "Role was not found.", 404)
            if role.is_system:
                raise GovernanceError(
                    "system_role_immutable", "System roles cannot be modified.", 400
                )
            if change.expected_version is not None and role.version != change.expected_version:
                raise GovernanceError(
                    "version_conflict", "Role was modified after this proposal.", 409
                )
            codes = sorted(set(after.get("permission_codes") or []))
            if not _grantable_for(actor, change.tenant, role.organization, codes):
                raise GovernanceError(
                    "privilege_escalation_blocked",
                    "Checker cannot grant all proposed permissions.",
                    403,
                )
            before_dict = _role_dict(role)
            current = {rp.permission.code for rp in RolePermission.objects.filter(role=role)}
            wanted = set(codes)
            RolePermission.objects.filter(role=role, permission__code__in=current - wanted).delete()
            existing = {rp.permission.code for rp in RolePermission.objects.filter(role=role)}
            to_add = [Permission.objects.get(code=c) for c in sorted(wanted - existing)]
            RolePermission.objects.bulk_create(
                [RolePermission(tenant=change.tenant, role=role, permission=p) for p in to_add]
            )
            role.version += 1
            role.save(update_fields=["version", "updated_at"])
            result = _role_dict(role)
            _audit_and_outbox(
                change,
                actor,
                "authorization.role.permissions.update",
                before_dict,
                {**result, "governance_change_id": str(change.id)},
                "authorization.role.permissions_changed",
                "role",
                role.id,
                {**result, "governance_change_id": str(change.id)},
            )
            return result
        if change.change_type == GovernanceChange.ChangeType.SENSITIVE_BOUNDARY:
            unit = (
                OrganizationalUnit.objects.select_for_update()
                .filter(id=after.get("unit_id"))
                .first()
            )
            if unit is None or unit.tenant_id != change.tenant_id:
                raise GovernanceError("not_found", "Unit was not found.", 404)
            if change.expected_version is not None and unit.version != change.expected_version:
                raise GovernanceError(
                    "version_conflict", "Unit was modified after this proposal.", 409
                )
            if not checker_authorized(change, actor, target_unit=unit):
                raise GovernanceError(
                    "privilege_escalation_blocked",
                    "Checker cannot manage this structure.",
                    403,
                )
            before_snapshot = boundary_snapshot(unit)
            before_dict = {
                "unit_id": str(unit.id),
                "code": unit.code,
                "sensitive_boundary": unit.sensitive_boundary,
                "version": unit.version,
                "boundary_path": before_snapshot,
                "boundary_unit_ids": boundary_path_ids(unit.id, unit, unit.organization_id),
            }
            # Recompute the path that WOULD be crossed for a scope above.
            unit.sensitive_boundary = bool(after.get("sensitive_boundary"))
            unit.version += 1
            unit.save(update_fields=["sensitive_boundary", "version", "updated_at"])
            after_snapshot = boundary_snapshot(unit)
            result = {
                "unit_id": str(unit.id),
                "code": unit.code,
                "sensitive_boundary": unit.sensitive_boundary,
                "version": unit.version,
                "boundary_path": after_snapshot,
            }
            _audit_and_outbox(
                change,
                actor,
                "authorization.sensitive_boundary.update",
                before_dict,
                {**result, "governance_change_id": str(change.id)},
                "authorization.sensitive_boundary.changed",
                "organizational_unit",
                unit.id,
                {**result, "governance_change_id": str(change.id)},
            )
            return result
        if change.change_type == GovernanceChange.ChangeType.DELEGATION_GRANT:
            from platform_core.authorization.delegation_service import (
                DelegationLifecycleError,
                apply_governance_approval,
            )

            try:
                result = apply_governance_approval(change, actor)
            except DelegationLifecycleError as exc:
                raise GovernanceError(exc.code, exc.message, exc.status) from exc
            if change.status == GovernanceChange.Status.APPLY_FAILED:
                _audit_and_outbox(
                    change,
                    actor,
                    "authorization.delegation_grant.governance_apply_failed",
                    None,
                    {
                        **result,
                        "governance_change_id": str(change.id),
                        "failure_reason": change.failure_reason,
                    },
                    "authorization.delegation_grant.governance_apply_failed",
                    "delegation_grant",
                    result["id"],
                    {
                        **result,
                        "governance_change_id": str(change.id),
                        "failure_reason": change.failure_reason,
                    },
                )
                return result
            _audit_and_outbox(
                change,
                actor,
                "authorization.delegation_grant.governance_apply",
                None,
                {**result, "governance_change_id": str(change.id)},
                "authorization.delegation_grant.governance_applied",
                "delegation_grant",
                result["id"],
                {**result, "governance_change_id": str(change.id)},
            )
            return result
        if change.change_type == GovernanceChange.ChangeType.ASSIGNMENT_CREATE:
            membership = TenantMembership.objects.filter(
                id=after.get("membership_id"), tenant=change.tenant, is_active=True
            ).first()
            role = Role.objects.filter(id=after.get("role_id"), tenant=change.tenant).first()
            unit = OrganizationalUnit.objects.filter(id=after.get("unit_id")).first()
            if membership is None or role is None or unit is None:
                raise GovernanceError("not_found", "Assignment target was not found.", 400)
            if role.status != Role.Status.ACTIVE or unit.status != "active":
                raise GovernanceError("invalid_target", "Role and unit must be active.", 400)
            if str(unit.organization_id) != str(after.get("organization_id")):
                raise GovernanceError("invalid_target", "Unit organization mismatch.", 400)
            codes = {rp.permission.code for rp in RolePermission.objects.filter(role=role)}
            if not _grantable_for(actor, change.tenant, unit.organization, codes, target_unit=unit):
                raise GovernanceError(
                    "privilege_escalation_blocked",
                    "Checker cannot grant all proposed permissions.",
                    403,
                )
            scope = ensure_scope(change.tenant, "unit", unit=unit)
            if RoleAssignment.objects.filter(
                tenant=change.tenant,
                membership=membership,
                role=role,
                scope=scope,
                status=RoleAssignment.Status.ACTIVE,
            ).exists():
                raise GovernanceError("assignment_exists", "Assignment already exists.", 409)
            assignment = RoleAssignment.objects.create(
                tenant=change.tenant,
                membership=membership,
                role=role,
                scope=scope,
                reason=change.reason,
                assigned_by=actor,
                source="governance",
            )
            result = {
                "id": str(assignment.id),
                "membership_id": str(membership.id),
                "role_code": role.code,
                "scope_type": "unit",
                "unit_id": str(unit.id),
                "organization_id": str(unit.organization_id),
                "permission_codes": sorted(codes),
            }
            _audit_and_outbox(
                change,
                actor,
                "authorization.assignment.create",
                None,
                {**result, "governance_change_id": str(change.id)},
                "authorization.assignment.created",
                "role_assignment",
                assignment.id,
                {**result, "governance_change_id": str(change.id)},
            )
            return result
        if change.change_type in {
            GovernanceChange.ChangeType.WORKFLOW_PUBLISH,
            GovernanceChange.ChangeType.WORKFLOW_ACTIVATE,
        }:
            from platform_core.workflow.governance import (
                WorkflowGovernanceError,
                apply_workflow_governance_change,
            )

            try:
                result = apply_workflow_governance_change(change=change, actor=actor)
            except WorkflowGovernanceError as exc:
                raise GovernanceError(exc.code, exc.message, exc.status) from exc
            action = (
                "workflow.version.published"
                if change.change_type == GovernanceChange.ChangeType.WORKFLOW_PUBLISH
                else "workflow.version.activated"
            )
            _audit_and_outbox(
                change,
                actor,
                action,
                result.get("before"),
                {**result, "governance_change_id": str(change.id)},
                action,
                "workflow_version",
                result["id"],
                {**result, "governance_change_id": str(change.id)},
            )
            return result
    raise GovernanceError("unsupported_type", "Unsupported governance change type.", 400)
