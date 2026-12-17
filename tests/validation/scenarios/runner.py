"""API-level validation scenario runner (Internal Validation v1).

Exercises real MOVA endpoints via Django's test Client (full middleware,
auth/session and tenant-context stack) against the disposable
``mova_validation`` database, plus persisted-state and audit assertions.
Run after ``validation_env up|reset`` with ``DATABASE_URL`` pointing at
the restricted ``mova_app`` role for that database. Expects a freshly
reset environment (scenario v1 from ``tests/validation/scenarios/v1.py``).
"""

from __future__ import annotations

from datetime import timedelta

from django.test import Client
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.authorization.models import (
    DelegationGrant,
    DelegationGrantPermission,
    Permission,
    Role,
    RoleAssignment,
)
from platform_core.authorization.services import evaluate_authorization
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization, OrganizationalUnit
from platform_core.tenants.context import tenant_context
from platform_core.tenants.models import Tenant

try:
    from .v1 import uid as _scenario_uid
except Exception:  # pragma: no cover - direct module execution fallback
    from tests.validation.scenarios.v1 import uid as _scenario_uid

BASE = "/api/v1/delegation-grants"
GOV = "/api/v1/authorization/governance-changes"


class _Checks:
    def __init__(self):
        self.results = []

    def add(self, name, ok, detail=""):
        self.results.append({"name": name, "ok": bool(ok), "detail": str(detail)[:300]})


def _user(key):
    return User.objects.get(email=f"validation.{key}@validation.local")


def _tm(tenant, user):
    with tenant_context(tenant.id):
        return TenantMembership.objects.get(tenant=tenant, user=user)


def _om(tenant, org, user):
    with tenant_context(tenant.id, org.id):
        return OrganizationMembership.objects.get(tenant=tenant, organization=org, user=user)


def _call(client, user, method, path, body=None, org=None, tenant_id=None):
    client.force_login(user)
    headers = {}
    if org is not None:
        headers["HTTP_X_ORGANIZATION_ID"] = str(org.id)
    if tenant_id is not None:
        headers["HTTP_X_TENANT_ID"] = str(tenant_id)
    fn = client.get if method == "GET" else client.post
    if method == "GET":
        return fn(path, **headers)
    return fn(path, data=body or {}, content_type="application/json", **headers)


def _evaluate(user, tm, om, tenant, org, code, target_unit=None):
    # Evaluator queries run under PostgreSQL FORCE RLS: establish the exact
    # tenant/organization context (transaction-local) for each evaluation.
    with tenant_context(tenant.id, org.id if org is not None else None):
        return evaluate_authorization(
            user=user,
            permission_code=code,
            tenant=tenant,
            organization=org,
            membership=tm,
            organization_membership=om,
            target_unit=target_unit,
        )


def run_all():
    c = _Checks()
    # Test Client defaults to HTTP_HOST=testserver, which dev settings
    # (correctly) reject; use an allowed local host outside the test runner.
    client = Client(HTTP_HOST="127.0.0.1")
    # Tenant rows are invisible without app.current_tenant set (FORCE RLS);
    # use the scenario's deterministic IDs to enter each tenant's context.
    with tenant_context(_scenario_uid("tenant:alpha")):
        alpha = Tenant.objects.get(slug="validation-alpha")
    with tenant_context(_scenario_uid("tenant:beta")):
        beta = Tenant.objects.get(slug="validation-beta")
    with tenant_context(alpha.id):
        hq = Organization.objects.get(tenant=alpha, code="VALHQ")
        lab = Organization.objects.get(tenant=alpha, code="VALLAB")
    with tenant_context(beta.id):
        beta_hq = Organization.objects.get(tenant=beta, code="BETAHQ")
    with tenant_context(alpha.id, hq.id):
        division = OrganizationalUnit.objects.get(tenant=alpha, organization=hq, code="VDIV")
        OrganizationalUnit.objects.get(tenant=alpha, organization=hq, code="VDEPT")
        team = OrganizationalUnit.objects.get(tenant=alpha, organization=hq, code="VTEAM")
    with tenant_context(alpha.id, lab.id):
        lab_root = OrganizationalUnit.objects.filter(tenant=alpha, organization=lab).first()

    admin, checker, delegator = _user("admin"), _user("checker"), _user("delegator")
    recipient, reader = _user("recipient"), _user("reader")
    creator, outsider = _user("creator"), _user("outsider")
    delegator_tm = _tm(alpha, delegator)
    delegator_om = _om(alpha, hq, delegator)
    recipient_tm, recipient_om = _tm(alpha, recipient), _om(alpha, hq, recipient)
    reader_tm, reader_om = _tm(alpha, reader), _om(alpha, hq, reader)
    creator_tm, creator_om = _tm(alpha, creator), _om(alpha, hq, creator)
    with tenant_context(alpha.id, hq.id):
        source_assignment = RoleAssignment.objects.get(
            tenant=alpha,
            membership=delegator_tm,
            role__code="owner",
            scope__scope_type="tenant",
            status="active",
        )

    def grant_body(recipient_membership, codes):
        now = timezone.now()
        return {
            "recipient_membership_id": str(recipient_membership.id),
            "source_assignment_id": str(source_assignment.id),
            "scope_type": "organization",
            "organization_id": str(hq.id),
            "permission_codes": codes,
            "reason": "Validation scenario v1",
            "effective_from": now.isoformat(),
            "expires_at": (now + timedelta(days=30)).isoformat(),
        }

    def recipient_eval(code):
        return _evaluate(recipient, recipient_tm, recipient_om, alpha, hq, code)

    # 1. Direct permission grants and successful access.
    resp = _call(client, delegator, "GET", "/api/v1/sites", org=hq)
    direct = _evaluate(delegator, delegator_tm, delegator_om, alpha, hq, "organization.site.read")
    c.add(
        "01_direct_access",
        resp.status_code == 200 and direct.allowed,
        f"sites={resp.status_code} evaluate={direct.allowed}/{direct.reason}",
    )

    # 2. Inherited permissions within scope limits (unit division -> team).
    resp = _call(
        client,
        admin,
        "GET",
        f"/api/v1/authorization/effective-access?user_id={reader.id}"
        f"&permission=organization.site.read&unit_id={team.id}",
        org=hq,
    )
    grants = resp.json().get("grants", []) if resp.status_code == 200 else []
    inherited = _evaluate(
        reader, reader_tm, reader_om, alpha, hq, "organization.site.read", target_unit=team
    )
    c.add(
        "02_inherited_access",
        resp.status_code == 200 and any(g.get("inherited") for g in grants) and inherited.allowed,
        f"api={resp.status_code} inherited_grants={len(grants)} evaluate={inherited.allowed}",
    )

    # 3. Denied access outside assigned scope.
    outsider_resp = _call(client, outsider, "GET", "/api/v1/sites", org=hq)
    cross_unit = _evaluate(
        reader, reader_tm, reader_om, alpha, hq, "organization.site.read", target_unit=lab_root
    )
    c.add(
        "03_denied_outside_scope",
        outsider_resp.status_code in {403, 404} and not cross_unit.allowed,
        f"outsider_sites={outsider_resp.status_code} cross_unit_allowed={cross_unit.allowed}",
    )

    # 4. Sensitive permission boundary: sensitive codes never inherit to descendants.
    creator_at_division = _evaluate(
        creator, creator_tm, creator_om, alpha, hq, "organization.site.create", target_unit=division
    )
    creator_at_team = _evaluate(
        creator, creator_tm, creator_om, alpha, hq, "organization.site.create", target_unit=team
    )
    c.add(
        "04_sensitive_boundary",
        creator_at_division.allowed and not creator_at_team.allowed,
        f"division={creator_at_division.allowed} "
        f"team={creator_at_team.allowed}/{creator_at_team.reason}",
    )

    # 5a. Tenant isolation on ordinary APIs.
    beta_admin = _user("beta-admin")
    probe = _call(client, beta_admin, "GET", "/api/v1/roles", org=hq)
    c.add(
        "05_tenant_isolation_roles",
        probe.status_code in {403, 404} and "VALHQ" not in probe.content.decode("utf-8", "ignore"),
        f"status={probe.status_code}",
    )

    # 6. Governance maker-checker separation (sensitive role creation).
    resp = _call(
        client,
        admin,
        "POST",
        "/api/v1/roles",
        {
            "code": "validation-gov-role",
            "name": "Validation Gov Role",
            "organization_id": str(hq.id),
            "permission_codes": ["organization.site.create"],
            "reason": "Validation governance scenario.",
        },
        org=hq,
    )
    gov_id = resp.json().get("id") if resp.status_code in {200, 201, 202} else None
    with tenant_context(alpha.id, hq.id):
        created_role = Role.objects.filter(tenant=alpha, code="validation-gov-role").exists()
    self_approve = (
        _call(client, admin, "POST", f"{GOV}/{gov_id}/approve", org=hq) if gov_id else None
    )
    checker_approve = (
        _call(client, checker, "POST", f"{GOV}/{gov_id}/approve", org=hq) if gov_id else None
    )
    with tenant_context(alpha.id, hq.id):
        applied_role = Role.objects.filter(tenant=alpha, code="validation-gov-role").exists()
    c.add(
        "06_governance_maker_checker",
        resp.status_code == 202
        and gov_id
        and not created_role
        and self_approve is not None
        and self_approve.status_code == 403
        and checker_approve is not None
        and checker_approve.status_code == 200
        and applied_role,
        f"create={resp.status_code} self={self_approve.status_code if self_approve else '-'} "
        f"checker={checker_approve.status_code if checker_approve else '-'} role={applied_role}",
    )

    # 7. Standard delegation creation and recipient acceptance.
    created = _call(
        client,
        delegator,
        "POST",
        BASE,
        grant_body(recipient_tm, ["organization.site.read"]),
        org=hq,
    )
    grant_id = created.json().get("id") if created.status_code == 201 else None
    before_accept = recipient_eval("organization.site.read")
    accepted = (
        _call(client, recipient, "POST", f"{BASE}/{grant_id}/accept", org=hq) if grant_id else None
    )
    after_accept = recipient_eval("organization.site.read")
    c.add(
        "07_delegation_standard_acceptance",
        created.status_code == 201
        and not before_accept.allowed
        and accepted is not None
        and accepted.status_code == 200
        and accepted.json().get("status") == "active"
        and after_accept.allowed,
        f"create={created.status_code} before={before_accept.allowed} "
        f"accept={accepted.status_code if accepted else '-'} after={after_accept.allowed}",
    )
    probe404 = None
    if grant_id:
        probe404 = _call(client, beta_admin, "GET", f"{BASE}/{grant_id}", org=beta_hq)
    c.add(
        "05b_tenant_isolation_delegation_detail",
        probe404 is not None and probe404.status_code == 404,
        f"status={probe404.status_code if probe404 else '-'}",
    )

    # 8. Sensitive delegation: acceptance and Tier-2 approval independently required.
    created_s = _call(
        client,
        delegator,
        "POST",
        BASE,
        grant_body(recipient_tm, ["organization.site.create"]),
        org=hq,
    )
    payload_s = created_s.json() if created_s.status_code in {201, 202} else {}
    s_grant_id, s_change_id = payload_s.get("id"), payload_s.get("governance_change_id")
    accepted_s = (
        _call(client, recipient, "POST", f"{BASE}/{s_grant_id}/accept", org=hq)
        if s_grant_id
        else None
    )
    eval_after_accept = recipient_eval("organization.site.create")
    approved_s = (
        _call(client, checker, "POST", f"{GOV}/{s_change_id}/approve", org=hq)
        if s_change_id
        else None
    )
    eval_after_approve = recipient_eval("organization.site.create")
    delegated_site = None
    if eval_after_approve.allowed:
        delegated_site = _call(
            client,
            recipient,
            "POST",
            "/api/v1/sites",
            {"organization_id": str(hq.id), "name": "Validation Delegated Site", "code": "VDEL-01"},
            org=hq,
        )
    c.add(
        "08_sensitive_delegation_governance_acceptance",
        created_s.status_code == 202
        and payload_s.get("lifecycle_state") == "awaiting_both"
        and accepted_s is not None
        and accepted_s.status_code == 200
        and not eval_after_accept.allowed
        and approved_s is not None
        and approved_s.status_code == 200
        and eval_after_approve.allowed,
        f"create={created_s.status_code} state={payload_s.get('lifecycle_state')} "
        f"after_accept={eval_after_accept.allowed} "
        f"approve={approved_s.status_code if approved_s else '-'} "
        f"after={eval_after_approve.allowed}",
    )

    # 9. Suspension, reactivation and terminal revocation.
    suspended = _call(
        client,
        delegator,
        "POST",
        f"{BASE}/{grant_id}/suspend",
        {"reason": "Validation pause"},
        org=hq,
    )
    eval_suspended = recipient_eval("organization.site.read")
    reactivated = _call(client, delegator, "POST", f"{BASE}/{grant_id}/reactivate", org=hq)
    eval_reactivated = recipient_eval("organization.site.read")
    revoked = _call(
        client, checker, "POST", f"{BASE}/{grant_id}/revoke", {"reason": "Validation done"}, org=hq
    )
    eval_revoked = recipient_eval("organization.site.read")
    terminal = _call(client, delegator, "POST", f"{BASE}/{grant_id}/reactivate", org=hq)
    c.add(
        "09_delegation_suspend_reactivate_revoke",
        suspended.status_code == 200
        and not eval_suspended.allowed
        and reactivated.status_code == 200
        and eval_reactivated.allowed
        and revoked.status_code == 200
        and not eval_revoked.allowed
        and terminal.status_code == 409,
        f"suspend={suspended.status_code}/{eval_suspended.allowed} "
        f"reactivate={reactivated.status_code}/{eval_reactivated.allowed} "
        f"revoke={revoked.status_code}/{eval_revoked.allowed} terminal={terminal.status_code}",
    )

    # 10. Audit history, acting-as attribution and outbox consistency.
    with tenant_context(alpha.id, hq.id):
        lifecycle_actions = set(
            AuditEvent.objects.filter(
                tenant=alpha, target_type="delegation_grant", target_id=str(grant_id)
            ).values_list("action", flat=True)
        )
        outbox_types = set(
            OutboxEvent.objects.filter(tenant=alpha, aggregate_type="delegation_grant").values_list(
                "event_type", flat=True
            )
        )
        delegated_events = (
            AuditEvent.objects.filter(tenant=alpha, delegation_grant_id=s_grant_id)
            if s_grant_id
            else AuditEvent.objects.none()
        )
        delegated_ok = any(
            str(e.acting_for_id) == str(delegator.id) and str(e.actor_id) == str(recipient.id)
            for e in delegated_events
        )
    expected_actions = {
        "authorization.delegation_grant.create",
        "authorization.delegation_grant.accepted",
        "authorization.delegation_grant.activated",
        "authorization.delegation_grant.suspended",
        "authorization.delegation_grant.revoked",
    }
    expected_outbox = {
        "authorization.delegation_grant.created",
        "authorization.delegation_grant.accepted",
        "authorization.delegation_grant.activated",
        "authorization.delegation_grant.suspended",
        "authorization.delegation_grant.revoked",
    }
    c.add(
        "10_audit_and_outbox",
        expected_actions <= lifecycle_actions
        and expected_outbox <= outbox_types
        and delegated_ok
        and delegated_site is not None
        and delegated_site.status_code == 201,
        f"actions={sorted(lifecycle_actions & expected_actions)} "
        f"delegated_attribution={delegated_ok} "
        f"delegated_site={delegated_site.status_code if delegated_site else '-'}",
    )

    # 11. Expired / invalid authorization (seeded lifecycle states, expired
    # grant and inactive membership).
    suspended_user, expired_user = _user("suspended"), _user("expired")
    suspended_eval = _evaluate(
        suspended_user,
        _tm(alpha, suspended_user),
        _om(alpha, hq, suspended_user),
        alpha,
        hq,
        "organization.site.read",
    )
    expired_eval = _evaluate(
        expired_user,
        _tm(alpha, expired_user),
        _om(alpha, hq, expired_user),
        alpha,
        hq,
        "organization.site.read",
    )
    revoked_user = _user("revoked")
    revoked_tm = _tm(alpha, revoked_user)
    created_x = _call(
        client, delegator, "POST", BASE, grant_body(revoked_tm, ["organization.site.read"]), org=hq
    )
    x_id = created_x.json().get("id") if created_x.status_code == 201 else None
    if x_id:
        _call(client, revoked_user, "POST", f"{BASE}/{x_id}/accept", org=hq)
        with tenant_context(alpha.id, hq.id):
            # Shift the whole window into the past (expiry must stay after
            # effective_from and within the 90-day maximum).
            DelegationGrant.objects.filter(id=x_id).update(
                effective_from=timezone.now() - timedelta(days=31),
                expires_at=timezone.now() - timedelta(days=1),
            )
    expired_grant_eval = _evaluate(
        revoked_user, revoked_tm, _om(alpha, hq, revoked_user), alpha, hq, "organization.site.read"
    )
    inactive_resp = _call(client, _user("inactive"), "GET", "/api/v1/roles", org=hq)
    c.add(
        "11_expired_invalid_authorization",
        not suspended_eval.allowed
        and not expired_eval.allowed
        and x_id is not None
        and not expired_grant_eval.allowed
        and inactive_resp.status_code in {403, 404},
        f"suspended={suspended_eval.allowed} expired_assign={expired_eval.allowed} "
        f"expired_grant={expired_grant_eval.allowed} inactive_api={inactive_resp.status_code} "
        f"probe_grant_created={x_id is not None}",
    )

    # 12. Privilege escalation: delegated manage cannot confer direct-only authority.
    now = timezone.now()
    outsider_tm = _tm(alpha, outsider)
    with tenant_context(alpha.id, hq.id):
        esc_grant = DelegationGrant.objects.create(
            tenant=alpha,
            organization=hq,
            delegator=delegator,
            delegator_membership=delegator_tm,
            recipient=outsider,
            recipient_membership=outsider_tm,
            source_assignment=source_assignment,
            scope=source_assignment.scope,
            status=DelegationGrant.Status.ACTIVE,
            acceptance_required=True,
            accepted_by=outsider,
            accepted_at=now,
            effective_from=now - timedelta(hours=1),
            expires_at=now + timedelta(days=30),
            reason="Validation escalation probe",
            created_by=delegator,
        )
        DelegationGrantPermission.objects.create(
            tenant=alpha,
            grant=esc_grant,
            permission=Permission.objects.get(code="authorization.delegation.manage"),
        )
    esc_resp = _call(
        client,
        admin,
        "POST",
        "/api/v1/roles",
        {
            "code": "validation-esc-role",
            "name": "Validation Esc Role",
            "organization_id": str(hq.id),
            "permission_codes": ["organization.site.create"],
            "reason": "Validation escalation probe.",
        },
        org=hq,
    )
    esc_change = esc_resp.json().get("id") if esc_resp.status_code == 202 else None
    esc_approve = (
        _call(client, outsider, "POST", f"{GOV}/{esc_change}/approve", org=hq)
        if esc_change
        else None
    )
    esc_create = _call(
        client, outsider, "POST", BASE, grant_body(reader_tm, ["organization.site.read"]), org=hq
    )
    member_create = _call(
        client,
        reader,
        "POST",
        "/api/v1/roles",
        {
            "code": "validation-member-role",
            "name": "Nope",
            "organization_id": str(hq.id),
            "permission_codes": ["organization.site.read"],
            "reason": "probe",
        },
        org=hq,
    )
    with tenant_context(alpha.id, hq.id):
        esc_role_created = Role.objects.filter(
            tenant=alpha, organization=hq, code="validation-esc-role"
        ).exists()
    # The outsider has HQ membership but no HQ assignment, so the HQ-bound
    # governance change is invisible under RLS: the approve endpoint hides its
    # existence (404) instead of confirming it (403). Either denial proves the
    # delegated manage permission did not confer direct-only checker authority,
    # and the persisted-state assertion below proves no role was created.
    c.add(
        "12_privilege_escalation_denied",
        esc_approve is not None
        and esc_approve.status_code in {403, 404}
        and not esc_role_created
        and esc_create.status_code == 403
        and member_create.status_code == 403,
        f"delegated_approve={esc_approve.status_code if esc_approve else '-'} "
        f"delegated_create={esc_create.status_code} member_create_role={member_create.status_code} "
        f"role_created={esc_role_created}",
    )

    return c.results
