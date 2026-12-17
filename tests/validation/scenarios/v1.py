"""Validation scenario v1 (fictional, deterministic, disposable).

Creates two tenants with organizations, units, a site, demo users and
authorization configuration exercising direct, inherited, sensitive,
expired/suspended/revoked and cross-tenant cases. Uses existing MOVA
bootstrap/structure services; it does not reimplement business rules.
All identities are fictional (@validation.local) and tenant/user/org/
membership/role IDs are deterministic (uuid5) so a reset reproduces the
same scenario. Re-running on an already-seeded database is idempotent.
"""

from __future__ import annotations

import os
import uuid
from datetime import timedelta

from django.utils import timezone

from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_permission_catalogue,
    ensure_system_roles,
)
from platform_core.authorization.models import Permission, Role, RoleAssignment, RolePermission
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization, OrganizationalUnit, Site
from platform_core.organizations.structure_service import create_unit, ensure_root_unit
from platform_core.tenants.context import tenant_context
from platform_core.tenants.models import Tenant

SCENARIO = "v1"
_NS = uuid.UUID("6d6f7661-7661-7661-7661-76616c696461")


def uid(key: str) -> uuid.UUID:
    return uuid.uuid5(_NS, f"validation-v1/{key}")


def _user(key: str, name: str) -> User:
    password = os.environ.get("MOVA_VALIDATION_DEMO_PASSWORD", "validation-pass")
    user, created = User.objects.get_or_create(
        email=f"validation.{key}@validation.local",
        defaults={"id": uid(f"user:{key}"), "full_name": name},
    )
    if created:
        user.set_password(password)
        user.save(update_fields=["password"])
    return user


def _memberships(tenant, user, key, *, role="member", orgs=(), active=True):
    tm, _ = TenantMembership.objects.get_or_create(
        tenant=tenant,
        user=user,
        defaults={"id": uid(f"tm:{key}"), "role": role, "is_active": active},
    )
    oms = {}
    for org in orgs:
        om, _ = OrganizationMembership.objects.get_or_create(
            tenant=tenant,
            organization=org,
            user=user,
            defaults={
                "id": uid(f"om:{key}:{org.code}"),
                "role": role,
                "is_active": active,
            },
        )
        oms[str(org.id)] = om
    return tm, oms


def _custom_role(tenant, org, code, permission_codes):
    ensure_permission_catalogue()
    role, _ = Role.objects.get_or_create(
        tenant=tenant,
        organization=org,
        code=code,
        defaults={"id": uid(f"role:{code}"), "name": code.title()},
    )
    for permission_code in permission_codes:
        RolePermission.objects.get_or_create(
            tenant=tenant,
            role=role,
            permission=Permission.objects.get(code=permission_code),
        )
    return role


def _unit(org, actor, code, name, unit_type_code, parent):
    existing = OrganizationalUnit.objects.filter(
        tenant_id=org.tenant_id, organization=org, code=code
    ).first()
    if existing is not None:
        return existing
    return create_unit(
        organization=org,
        actor=actor,
        code=code,
        name=name,
        unit_type_code=unit_type_code,
        parent_unit=parent,
    )


def seed_v1() -> dict:
    """Seed (idempotently) and return string IDs for the v1 scenario."""
    now = timezone.now()
    # Tenants RLS requires app.current_tenant to match the new row.
    with tenant_context(uid("tenant:alpha")):
        alpha, _ = Tenant.objects.get_or_create(
            slug="validation-alpha",
            defaults={"id": uid("tenant:alpha"), "name": "Validation Alpha (fictional)"},
        )
    with tenant_context(uid("tenant:beta")):
        beta, _ = Tenant.objects.get_or_create(
            slug="validation-beta",
            defaults={"id": uid("tenant:beta"), "name": "Validation Beta (fictional)"},
        )
    with tenant_context(alpha.id):
        hq, _ = Organization.objects.get_or_create(
            tenant=alpha,
            code="VALHQ",
            defaults={"id": uid("org:alpha-hq"), "name": "Validation HQ"},
        )
        lab, _ = Organization.objects.get_or_create(
            tenant=alpha,
            code="VALLAB",
            defaults={"id": uid("org:alpha-lab"), "name": "Validation Lab"},
        )
        Organization.objects.get_or_create(
            tenant=alpha,
            code="VALOLD",
            defaults={
                "id": uid("org:alpha-old"),
                "name": "Validation Archived",
                "status": Organization.Status.ARCHIVED,
            },
        )
    with tenant_context(beta.id):
        beta_hq, _ = Organization.objects.get_or_create(
            tenant=beta,
            code="BETAHQ",
            defaults={"id": uid("org:beta-hq"), "name": "Validation Beta HQ"},
        )

    # Fictional demo users (no real personal data).
    people = {
        key: _user(key, f"Validation {key.title()}")
        for key in (
            "admin",
            "checker",
            "delegator",
            "recipient",
            "reader",
            "creator",
            "outsider",
            "inactive",
            "suspended",
            "expired",
            "revoked",
            "beta-admin",
            "beta-member",
        )
    }

    with tenant_context(alpha.id, hq.id):
        roles = ensure_system_roles(alpha)
        reader_role = _custom_role(alpha, hq, "validation-reader", ["organization.site.read"])
        creator_role = _custom_role(alpha, hq, "validation-creator", ["organization.site.create"])
        admin_tm, _ = _memberships(alpha, people["admin"], "admin", role="owner", orgs=[hq])
        checker_tm, _ = _memberships(alpha, people["checker"], "checker", role="owner", orgs=[hq])
        delegator_tm, delegator_oms = _memberships(
            alpha, people["delegator"], "delegator", role="owner", orgs=[hq]
        )
        recipient_tm, recipient_oms = _memberships(
            alpha, people["recipient"], "recipient", orgs=[hq]
        )
        reader_tm, reader_oms = _memberships(alpha, people["reader"], "reader", orgs=[hq])
        creator_tm, creator_oms = _memberships(alpha, people["creator"], "creator", orgs=[hq])
        # Outsider: member assignment in LAB only, plus an HQ organization
        # membership with no HQ assignment. The HQ membership lets scenario
        # check 12 reach the direct-only governance boundary (403) instead
        # of failing earlier at the organization selector (404).
        outsider_tm, outsider_oms = _memberships(
            alpha, people["outsider"], "outsider", orgs=[lab, hq]
        )
        inactive_tm, _ = _memberships(
            alpha, people["inactive"], "inactive", orgs=[hq], active=False
        )
        suspended_tm, suspended_oms = _memberships(
            alpha, people["suspended"], "suspended", orgs=[hq]
        )
        expired_tm, expired_oms = _memberships(alpha, people["expired"], "expired", orgs=[hq])
        revoked_tm, revoked_oms = _memberships(alpha, people["revoked"], "revoked", orgs=[hq])

        root = ensure_root_unit(hq, actor=people["admin"])
        division = _unit(hq, people["admin"], "VDIV", "Validation Division", "division", root)
        department = _unit(
            hq, people["admin"], "VDEPT", "Validation Department", "department", division
        )
        team = _unit(hq, people["admin"], "VTEAM", "Validation Team", "unit", department)
        if not department.sensitive_boundary:
            department.sensitive_boundary = True
            department.save(update_fields=["sensitive_boundary", "updated_at"])
        with tenant_context(alpha.id, lab.id):
            lab_root = ensure_root_unit(lab, actor=people["admin"])
        Site.objects.get_or_create(
            tenant=alpha,
            organization=hq,
            code="VHQ-01",
            defaults={"id": uid("site:hq"), "name": "Validation HQ Site"},
        )
        Site.objects.get_or_create(
            tenant=alpha,
            organization=lab,
            code="VLAB-01",
            defaults={"id": uid("site:lab"), "name": "Validation Lab Site"},
        )

        # Access-scope RLS is context-exact. NOTE: SET LOCAL from a nested
        # tenant_context leaks into the outer transaction on savepoint
        # release, so every group below (re-)enters its exact context.
        with tenant_context(alpha.id):
            for tm in (admin_tm, checker_tm, delegator_tm):
                ensure_assignment(
                    alpha, tm, roles["owner"], scope_type="tenant", source="validation"
                )
        with tenant_context(alpha.id, lab.id):
            ensure_assignment(
                alpha,
                outsider_tm,
                roles["member"],
                scope_type="organization",
                organization=lab,
                source="validation",
            )
        with tenant_context(alpha.id, hq.id):
            for tm in (admin_tm, checker_tm, delegator_tm):
                ensure_assignment(
                    alpha,
                    tm,
                    roles["owner"],
                    scope_type="organization",
                    organization=hq,
                    source="validation",
                )
            ensure_assignment(
                alpha, reader_tm, reader_role, scope_type="unit", unit=division, source="validation"
            )
            ensure_assignment(
                alpha,
                creator_tm,
                creator_role,
                scope_type="unit",
                unit=division,
                source="validation",
            )
            suspended_assignment = ensure_assignment(
                alpha,
                suspended_tm,
                reader_role,
                scope_type="organization",
                organization=hq,
                source="validation",
            )
            RoleAssignment.objects.filter(id=suspended_assignment.id).update(
                status=RoleAssignment.Status.SUSPENDED
            )
            expired_assignment = ensure_assignment(
                alpha,
                expired_tm,
                reader_role,
                scope_type="organization",
                organization=hq,
                source="validation",
            )
            RoleAssignment.objects.filter(id=expired_assignment.id).update(
                effective_to=now - timedelta(days=1)
            )
            revoked_assignment = ensure_assignment(
                alpha,
                revoked_tm,
                reader_role,
                scope_type="organization",
                organization=hq,
                source="validation",
            )
            RoleAssignment.objects.filter(id=revoked_assignment.id).update(
                status=RoleAssignment.Status.REVOKED
            )

    with tenant_context(beta.id, beta_hq.id):
        beta_roles = ensure_system_roles(beta)
        beta_admin_tm, _ = _memberships(
            beta, people["beta-admin"], "beta-admin", role="owner", orgs=[beta_hq]
        )
        beta_member_tm, _ = _memberships(beta, people["beta-member"], "beta-member", orgs=[beta_hq])
        with tenant_context(beta.id):
            ensure_assignment(
                beta, beta_admin_tm, beta_roles["owner"], scope_type="tenant", source="validation"
            )
            ensure_assignment(
                beta, beta_member_tm, beta_roles["member"], scope_type="tenant", source="validation"
            )

    def om(oms, org):
        return oms.get(str(org.id))

    return {
        "scenario": SCENARIO,
        "tenant_alpha_id": str(alpha.id),
        "tenant_beta_id": str(beta.id),
        "org_hq_id": str(hq.id),
        "org_lab_id": str(lab.id),
        "org_beta_id": str(beta_hq.id),
        "lab_root_unit_id": str(lab_root.id),
        "division_unit_id": str(division.id),
        "department_unit_id": str(department.id),
        "team_unit_id": str(team.id),
        "users": {key: str(user.id) for key, user in people.items()},
        "memberships": {
            "delegator": str(delegator_tm.id),
            "recipient": str(recipient_tm.id),
            "reader": str(reader_tm.id),
            "creator": str(creator_tm.id),
        },
        "org_memberships": {
            "delegator": str(om(delegator_oms, hq).id),
            "recipient": str(om(recipient_oms, hq).id),
            "reader": str(om(reader_oms, hq).id),
            "creator": str(om(creator_oms, hq).id),
        },
    }
