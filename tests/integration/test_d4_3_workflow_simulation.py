"""D4.3 deterministic workflow simulation tests.

These tests use SQLite as functional evidence. They verify route evaluation,
resolver integration, tenant/organisation filtering, deterministic output and
the absence of database writes. PostgreSQL FORCE RLS behaviour remains covered
by the existing gated security modules; no schema change is introduced by D4.3.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from platform_core.audit.models import AuditEvent
from platform_core.authorization.models import (
    AccessScope,
    GovernanceChange,
    Role,
    RoleAssignment,
)
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import (
    OrganizationMembership,
    ReportingLine,
    TenantMembership,
    UnitAssignment,
    User,
)
from platform_core.organizations.models import (
    Organization,
    OrganizationalUnit,
    UnitPlacement,
    UnitType,
)
from platform_core.tenants.models import Tenant
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion
from platform_core.workflow.resolvers import (
    UNSUPPORTED,
    resolve_group_resolver,
)
from platform_core.workflow.simulation import (
    RequesterContext,
    SimulationInput,
    TransactionContext,
    simulate_workflow,
)

AS_OF = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
VALID_FROM = AS_OF - timedelta(days=10)


def make_user(email: str, full_name: str) -> User:
    return User.objects.create_user(
        email=email,
        password="test-pass",
        full_name=full_name,
    )


def add_membership(tenant: Tenant, organization: Organization, user: User) -> TenantMembership:
    TenantMembership.objects.get_or_create(tenant=tenant, user=user)
    OrganizationMembership.objects.get_or_create(
        tenant=tenant, organization=organization, user=user
    )
    return TenantMembership.objects.get(tenant=tenant, user=user)


def unit_type(code: str, label: str, can_contain: bool = True) -> UnitType:
    obj, _ = UnitType.objects.get_or_create(
        code=code,
        defaults={
            "label": label,
            "can_contain": can_contain,
            "is_cost_bearing": False,
            "is_location": False,
            "is_system": True,
        },
    )
    return obj


def make_unit(tenant, organization, code, name, type_code="department", parent=None):
    unit = OrganizationalUnit.objects.create(
        tenant=tenant,
        organization=organization,
        unit_type=unit_type(type_code, type_code.replace("_", " ").title()),
        code=code,
        name=name,
    )
    UnitPlacement.objects.create(
        tenant=tenant,
        organization=organization,
        unit=unit,
        parent_unit=parent,
        valid_from=VALID_FROM,
    )
    return unit


def assign_unit(tenant, organization, user, unit, kind, valid_from=VALID_FROM):
    return UnitAssignment.objects.create(
        tenant=tenant,
        organization=organization,
        user=user,
        unit=unit,
        kind=kind,
        status=UnitAssignment.Status.ACTIVE,
        valid_from=valid_from,
    )


def report_to(tenant, organization, user, manager, valid_from=VALID_FROM):
    return ReportingLine.objects.create(
        tenant=tenant,
        organization=organization,
        user=user,
        manager=manager,
        line_type=ReportingLine.LineType.SOLID,
        status=ReportingLine.Status.ACTIVE,
        valid_from=valid_from,
    )


def add_role_assignment(
    *,
    tenant,
    organization,
    role,
    user,
    scope_type=AccessScope.ScopeType.ORGANIZATION,
    effective_from=VALID_FROM,
):
    membership = TenantMembership.objects.get(tenant=tenant, user=user)
    if scope_type == AccessScope.ScopeType.ORGANIZATION:
        scope = AccessScope.objects.create(
            tenant=tenant,
            organization=organization,
            scope_type=scope_type,
            label=f"{role.code} org scope",
        )
    else:
        scope = AccessScope.objects.create(
            tenant=tenant,
            scope_type=scope_type,
            label=f"{role.code} tenant scope",
        )
    return RoleAssignment.objects.create(
        tenant=tenant,
        membership=membership,
        role=role,
        scope=scope,
        status=RoleAssignment.Status.ACTIVE,
        effective_from=effective_from,
    )


@pytest.fixture()
def sim_data(db):
    tenant = Tenant.objects.create(name="D43 Tenant", slug="d43-tenant")
    other_tenant = Tenant.objects.create(name="D43 Other Tenant", slug="d43-other-tenant")
    org = Organization.objects.create(tenant=tenant, name="D43 Org", code="D43ORG")
    other_org = Organization.objects.create(tenant=tenant, name="D43 Other", code="D43OTHER")
    other_tenant_org = Organization.objects.create(
        tenant=other_tenant, name="D43 Elsewhere", code="D43ELSE"
    )

    requester = make_user("d43-requester@mova.local", "Requester Person")
    requester_no_manager = make_user("d43-no-manager@mova.local", "No Manager")
    manager = make_user("d43-manager@mova.local", "Line Manager")
    parent_manager = make_user("d43-parent-manager@mova.local", "Parent Manager")
    functional_lead = make_user("d43-functional@mova.local", "Functional Lead")
    role_holder = make_user("d43-role-holder@mova.local", "Finance Approver")
    other_role_holder = make_user("d43-other-role@mova.local", "Other Finance")
    other_org_user = make_user("d43-other-org@mova.local", "Other Org Manager")
    outsider = make_user("d43-outsider@mova.local", "Outsider")

    for user in (
        requester,
        requester_no_manager,
        manager,
        parent_manager,
        functional_lead,
        role_holder,
        other_role_holder,
    ):
        add_membership(tenant, org, user)
    add_membership(tenant, other_org, other_org_user)

    root = make_unit(tenant, org, "ROOT", "Organisation root", "legal_entity")
    department = make_unit(tenant, org, "FIN", "Finance", parent=root)
    child = make_unit(tenant, org, "FIN_OPS", "Finance operations", parent=department)
    other_unit = make_unit(tenant, other_org, "OTH", "Other unit")

    assign_unit(tenant, org, manager, department, UnitAssignment.Kind.MANAGER)
    assign_unit(tenant, org, parent_manager, root, UnitAssignment.Kind.MANAGER)
    assign_unit(
        tenant, org, functional_lead, department, UnitAssignment.Kind.FUNCTIONAL_LEAD
    )
    report_to(tenant, org, requester, manager)
    assign_unit(
        tenant, other_org, other_org_user, other_unit, UnitAssignment.Kind.MANAGER
    )

    role = Role.objects.create(
        tenant=tenant,
        organization=org,
        code="finance.approver",
        name="Finance approver",
    )
    add_role_assignment(
        tenant=tenant,
        organization=org,
        role=role,
        user=role_holder,
    )

    other_role = Role.objects.create(
        tenant=tenant,
        organization=other_org,
        code="other.approver",
        name="Other approver",
    )
    add_role_assignment(
        tenant=tenant,
        organization=other_org,
        role=other_role,
        user=other_role_holder,
        scope_type=AccessScope.ScopeType.ORGANIZATION,
    )
    add_membership(tenant, other_org, other_role_holder)

    definition = WorkflowDefinition.objects.create(
        tenant=tenant,
        organization=org,
        code="D43_APPROVAL",
        domain="procurement",
        transaction_type="requisition",
        name="D43 approval",
    )
    return {
        "tenant": tenant,
        "other_tenant": other_tenant,
        "org": org,
        "other_org": other_org,
        "other_tenant_org": other_tenant_org,
        "requester": requester,
        "requester_no_manager": requester_no_manager,
        "manager": manager,
        "parent_manager": parent_manager,
        "functional_lead": functional_lead,
        "role_holder": role_holder,
        "other_role_holder": other_role_holder,
        "other_org_user": other_org_user,
        "outsider": outsider,
        "root": root,
        "department": department,
        "child": child,
        "other_unit": other_unit,
        "role": role,
        "other_role": other_role,
        "definition": definition,
    }


def group(identifier, resolver, quorum=None, **extra):
    data = {
        "id": identifier,
        "resolver": resolver,
        "quorum": quorum or {"type": "any"},
    }
    data.update(extra)
    return data


def stage(identifier, groups, on_reject="reject", **extra):
    data = {
        "id": identifier,
        "name": identifier.replace("_", " ").title(),
        "approval_groups": groups,
        "on_reject": on_reject,
    }
    data.update(extra)
    return data


def make_version(data, stages, sequence=None, schema_version=1):
    if sequence is None:
        last = (
            WorkflowVersion.objects.filter(definition=data["definition"])
            .order_by("-sequence")
            .values_list("sequence", flat=True)
            .first()
        )
        sequence = (last or 0) + 1
    configuration = {"schema_version": schema_version, "stages": stages}
    return WorkflowVersion.objects.create(
        tenant=data["tenant"],
        organization=data["org"],
        definition=data["definition"],
        sequence=sequence,
        configuration=configuration,
    )


def make_input(
    data,
    version,
    *,
    transaction=None,
    requester=None,
    as_of=AS_OF,
    decisions=None,
    resubmission_attempts=None,
    tenant_id=None,
    organization_id=None,
    definition_id=None,
    version_id=None,
    version_sequence=None,
    schema_version=None,
    configuration=None,
):
    config = (
        copy.deepcopy(version.configuration)
        if configuration is None
        else configuration
    )
    raw_schema = config.get("schema_version") if isinstance(config, dict) else None
    return SimulationInput(
        tenant_id=tenant_id or data["tenant"].id,
        organization_id=organization_id or data["org"].id,
        definition_id=definition_id or data["definition"].id,
        version_id=version_id or version.id,
        version_sequence=(
            version.sequence if version_sequence is None else version_sequence
        ),
        configuration=config,
        schema_version=(
            raw_schema
            if schema_version is None and isinstance(raw_schema, int)
            else (1 if schema_version is None else schema_version)
        ),
        transaction=transaction
        or TransactionContext(
            amount=Decimal("1000"),
            category="IT_EQUIPMENT",
            project="PROJECT-ALPHA",
            site="SITE_MAIN",
            department="FIN",
            cost_centre="CC_FIN",
            unit_id=data["department"].id,
        ),
        requester=requester or RequesterContext(user_id=data["requester"].id),
        as_of=as_of,
        decisions=decisions or {},
        resubmission_attempts=resubmission_attempts or {},
    )


def issue_codes(result):
    return {(issue.code, issue.path) for issue in result.errors + result.warnings}


def stage_group_config(quorum=None, resolver=None):
    return [
        stage(
            "approval",
            [
                group(
                    "manager_group",
                    resolver or {"type": "requester_manager"},
                    quorum=quorum or {"type": "any"},
                )
            ],
        )
    ]


# --- Valid sequential and parallel workflows --------------------------------


@pytest.mark.django_db
def test_sequential_workflow_approved_and_deterministic(sim_data):
    version = make_version(
        sim_data,
        [
            stage(
                "line_manager",
                [
                    group(
                        "line_manager_group",
                        {"type": "requester_manager"},
                    )
                ],
                sla={"approval_timeout_minutes": 120, "reminder_after_minutes": 30},
                policy={"allow_reassign": True, "allow_delegate": False},
            ),
            stage(
                "finance",
                [
                    group(
                        "finance_group",
                        {"type": "role_holder", "role_code": "finance.approver"},
                    )
                ],
            ),
        ],
    )
    simulation_input = make_input(sim_data, version)
    first = simulate_workflow(simulation_input)
    second = simulate_workflow(simulation_input)

    assert first.status == "completed"
    assert first.route_outcome == "approved"
    assert first.schema_version == 1
    assert first.definition_id == sim_data["definition"].id
    assert first.version_id == version.id
    assert first.version_sequence == 1
    assert first.as_of == AS_OF
    assert [item.id for item in first.stages] == ["line_manager", "finance"]
    assert [item.order for item in first.stages] == [1, 2]
    assert all(item.status == "approved" for item in first.stages)
    assert first.stages[0].groups[0].resolver_outcome.approvers[0].user_id == (
        sim_data["manager"].id
    )
    assert first.stages[1].groups[0].resolver_outcome.approvers[0].user_id == (
        sim_data["role_holder"].id
    )
    assert first.stages[0].sla == {
        "approval_timeout_minutes": 120,
        "reminder_after_minutes": 30,
    }
    assert first.stages[0].policy == {
        "allow_reassign": True,
        "allow_delegate": False,
    }
    assert first.errors == ()
    assert first.warnings == ()
    assert first.stages[0].groups[0].decision_counts == {
        "approve": 1,
        "reject": 0,
        "abstain": 0,
        "explicit": 0,
        "defaulted": 1,
    }
    assert first.as_dict() == second.as_dict()


@pytest.mark.django_db
def test_parallel_groups_and_group_quorum_combinations(sim_data):
    def make_parallel(group_quorum, condition=None):
        groups = [
            group(
                "finance",
                {"type": "role_holder", "role_code": "finance.approver"},
            ),
            group("functional", {"type": "functional_lead"}),
        ]
        if condition is not None:
            groups[1]["condition"] = condition
        return make_version(
            sim_data,
            [stage("parallel", groups, group_quorum=group_quorum)],
        )

    for quorum in (
        {"type": "any"},
        {"type": "all"},
        {"type": "count", "count": 1},
        {"type": "count", "count": 2},
        {"type": "percentage", "percentage": 1},
        {"type": "percentage", "percentage": 100},
    ):
        result = simulate_workflow(make_input(sim_data, make_parallel(quorum)))
        assert result.status == "completed", (quorum, result.as_dict())
        assert result.route_outcome == "approved"
        assert result.stages[0].group_quorum.status == "met"

    # One group is skipped by condition: "all" applies to eligible groups only.
    skipped_group = make_parallel(
        {"type": "all"},
        condition={
            "operand": "transaction.category",
            "operator": "eq",
            "value": "OTHER",
        },
    )
    result = simulate_workflow(make_input(sim_data, skipped_group))
    assert result.route_outcome == "approved"
    assert result.stages[0].groups[1].status == "skipped"
    assert result.stages[0].group_quorum.eligible == 1
    assert result.stages[0].group_quorum.required == 1

    # count=2 with one skipped group is not reachable at runtime.
    unreachable = make_parallel(
        {"type": "count", "count": 2},
        condition={
            "operand": "transaction.category",
            "operator": "eq",
            "value": "OTHER",
        },
    )
    result = simulate_workflow(make_input(sim_data, unreachable))
    assert result.status == "completed"
    assert result.route_outcome == "incomplete"
    assert result.stages[0].status == "quorum_not_met"
    assert ("quorum.exceeds_eligible", "stages[0].group_quorum") in issue_codes(result)

    # A rejection in any eligible group rejects the stage even when another
    # group approves and group_quorum is "any".
    split_version = make_parallel({"type": "any"})
    decisions = {
        "finance": {str(sim_data["role_holder"].id): "reject"},
    }
    result = simulate_workflow(
        make_input(sim_data, split_version, decisions=decisions)
    )
    assert result.status == "completed"
    assert result.route_outcome == "rejected"
    assert result.stages[0].status == "rejected"


@pytest.mark.django_db
def test_approver_quorum_boundaries_any_all_count_percentage(sim_data):
    second_holder = make_user("d43-role-holder-2@mova.local", "Second Finance Approver")
    add_membership(sim_data["tenant"], sim_data["org"], second_holder)
    add_role_assignment(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        role=sim_data["role"],
        user=second_holder,
    )

    def run(quorum, decisions):
        version = make_version(
            sim_data,
            [
                stage(
                    "finance",
                    [
                        group(
                            "finance_group",
                            {"type": "role_holder", "role_code": "finance.approver"},
                            quorum=quorum,
                        )
                    ],
                )
            ],
        )
        return simulate_workflow(
            make_input(
                sim_data,
                version,
                decisions={"finance_group": decisions},
            )
        )

    holders = [sim_data["role_holder"].id, second_holder.id]
    approve = {str(holders[0]): "approve", str(holders[1]): "approve"}
    split = {str(holders[0]): "approve", str(holders[1]): "reject"}
    one_abstain = {str(holders[0]): "approve", str(holders[1]): "abstain"}

    result = run({"type": "any"}, split)
    assert result.stages[0].groups[0].status == "approved"

    result = run({"type": "all"}, split)
    assert result.stages[0].groups[0].status == "rejected"
    assert result.route_outcome == "rejected"

    result = run({"type": "count", "count": 2}, approve)
    assert result.stages[0].groups[0].status == "approved"

    result = run({"type": "count", "count": 2}, split)
    assert result.stages[0].groups[0].status == "rejected"

    result = run({"type": "percentage", "percentage": 50}, split)
    assert result.stages[0].groups[0].quorum.required == 1
    assert result.stages[0].groups[0].status == "approved"

    result = run({"type": "percentage", "percentage": 100}, split)
    assert result.stages[0].groups[0].status == "rejected"

    result = run({"type": "count", "count": 3}, approve)
    assert result.status == "completed"
    assert result.route_outcome == "incomplete"
    assert result.stages[0].groups[0].status == "quorum_not_met"
    assert (
        "quorum.exceeds_eligible",
        "stages[0].approval_groups[0].quorum",
    ) in issue_codes(result)

    result = run({"type": "all"}, one_abstain)
    assert result.stages[0].groups[0].status == "quorum_not_met"
    assert result.route_outcome == "incomplete"


# --- Conditions -------------------------------------------------------------


@pytest.mark.django_db
def test_conditions_skip_stage_and_group(sim_data):
    version = make_version(
        sim_data,
        [
            stage(
                "matches",
                [
                    group(
                        "matches_group",
                        {"type": "requester_manager"},
                        condition={
                            "operand": "transaction.category",
                            "operator": "in",
                            "value": ["IT_EQUIPMENT", "SERVICES"],
                        },
                    )
                ],
                condition={
                    "operand": "transaction.amount",
                    "operator": "gte",
                    "value": 500,
                },
            ),
            stage(
                "does_not_match",
                [group("skipped_group", {"type": "requester_manager"})],
                condition={
                    "operand": "transaction.amount",
                    "operator": "gt",
                    "value": 5000,
                },
            ),
            stage(
                "all_groups_skipped",
                [
                    group(
                        "skipped_by_group_condition",
                        {"type": "requester_manager"},
                        condition={
                            "operand": "transaction.project",
                            "operator": "eq",
                            "value": "OTHER",
                        },
                    )
                ],
            ),
        ],
    )
    result = simulate_workflow(make_input(sim_data, version))
    assert result.status == "completed"
    assert result.route_outcome == "approved"
    assert result.stages[0].status == "approved"
    assert result.stages[0].condition.status == "matched"
    assert result.stages[0].groups[0].condition.status == "matched"
    assert result.stages[1].status == "skipped"
    assert result.stages[1].condition.status == "not_matched"
    assert result.stages[1].groups == ()
    assert result.stages[2].status == "skipped"
    assert result.stages[2].groups[0].status == "skipped"
    assert result.stages[2].groups[0].resolver_outcome.status == "not_evaluated"


@pytest.mark.django_db
def test_composite_guards_and_missing_operand_blocks(sim_data):
    version = make_version(
        sim_data,
        [
            stage(
                "composite",
                [
                    group(
                        "composite_group",
                        {"type": "requester_manager"},
                        condition={
                            "all": [
                                {
                                    "any": [
                                        {
                                            "operand": "transaction.department",
                                            "operator": "eq",
                                            "value": "FIN",
                                        },
                                        {
                                            "operand": "transaction.site",
                                            "operator": "eq",
                                            "value": "OTHER",
                                        },
                                    ]
                                },
                                {
                                    "operand": "transaction.cost_centre",
                                    "operator": "not_in",
                                    "value": ["CC_BLOCKED"],
                                },
                            ]
                        },
                    )
                ],
            )
        ],
    )
    result = simulate_workflow(make_input(sim_data, version))
    assert result.route_outcome == "approved"
    assert result.stages[0].groups[0].condition.status == "matched"
    assert len(result.stages[0].groups[0].condition.branches) == 2

    missing = make_version(
        sim_data,
        [
            stage(
                "missing",
                [group("missing_group", {"type": "requester_manager"})],
                condition={
                    "operand": "transaction.department",
                    "operator": "eq",
                    "value": "FIN",
                },
            )
        ],
        sequence=2,
    )
    transaction = TransactionContext(amount=Decimal("10"), unit_id=sim_data["department"].id)
    result = simulate_workflow(make_input(sim_data, missing, transaction=transaction))
    assert result.status == "blocked"
    assert result.route_outcome == "incomplete"
    assert result.stages[0].status == "blocked"
    assert (
        "condition.insufficient_context",
        "stages[0].condition",
    ) in issue_codes(result)


# --- Rejection, return and resubmission ------------------------------------


@pytest.mark.django_db
def test_reject_and_return_paths_with_resubmission_limits(sim_data):
    reject_version = make_version(
        sim_data,
        stage_group_config(),
        sequence=1,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            reject_version,
            decisions={"manager_group": {str(sim_data["manager"].id): "reject"}},
        )
    )
    assert result.status == "completed"
    assert result.route_outcome == "rejected"
    assert result.stages[0].status == "rejected"
    assert result.rejection["outcome"] == "rejected"
    assert result.rejection["on_reject"] == "reject"

    return_config = [
        stage("first", [group("first_group", {"type": "requester_manager"})]),
        stage(
            "second",
            [group("second_group", {"type": "requester_manager"})],
            on_reject="return_for_correction",
            return_to_stage_id="first",
            resubmission={"max_attempts": 2, "require_comment": True},
        ),
    ]
    return_version = make_version(sim_data, return_config, sequence=2)
    decisions = {"second_group": {str(sim_data["manager"].id): "reject"}}
    result = simulate_workflow(
        make_input(
            sim_data,
            return_version,
            decisions=decisions,
            resubmission_attempts={"second": 0},
        )
    )
    assert result.status == "completed"
    assert result.route_outcome == "returned"
    assert result.rejection["outcome"] == "returned_to_stage"
    assert result.rejection["return_to_stage_id"] == "first"
    assert result.rejection["attempts_used"] == 0
    assert result.rejection["max_attempts"] == 2
    assert result.rejection["remaining_attempts"] == 2
    assert result.rejection["require_comment"] is True
    assert (
        "resubmission.comment_required",
        "stages[1].resubmission.require_comment",
    ) in issue_codes(result)

    exhausted = simulate_workflow(
        make_input(
            sim_data,
            return_version,
            decisions=decisions,
            resubmission_attempts={"second": 2},
        )
    )
    assert exhausted.status == "completed"
    assert exhausted.route_outcome == "rejected"
    assert exhausted.rejection["outcome"] == "resubmission_exhausted"
    assert (
        "resubmission.exhausted",
        "stages[1].resubmission.max_attempts",
    ) in issue_codes(exhausted)

    requester_return = make_version(
        sim_data,
        [
            stage(
                "only",
                [group("only_group", {"type": "requester_manager"})],
                on_reject="return_for_correction",
            )
        ],
        sequence=3,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            requester_return,
            decisions={"only_group": {str(sim_data["manager"].id): "reject"}},
        )
    )
    assert result.route_outcome == "returned"
    assert result.rejection["outcome"] == "returned_to_requester"
    assert result.rejection["return_to_stage_id"] is None


# --- Resolver success and failure cases ------------------------------------


@pytest.mark.django_db
def test_unit_manager_exact_ancestor_fallback_and_failures(sim_data):
    exact_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "unit_manager"}),
        sequence=1,
    )
    result = simulate_workflow(make_input(sim_data, exact_version))
    assert result.route_outcome == "approved"
    resolver = result.stages[0].groups[0].resolver_outcome
    assert resolver.status == "resolved"
    assert resolver.approvers[0].user_id == sim_data["manager"].id
    assert resolver.matched_unit_id == sim_data["department"].id

    fallback_version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "unit_manager", "ancestor_fallback": True}
        ),
        sequence=2,
    )
    child_transaction = TransactionContext(
        amount=Decimal("10"), unit_id=sim_data["child"].id
    )
    result = simulate_workflow(
        make_input(sim_data, fallback_version, transaction=child_transaction)
    )
    resolver = result.stages[0].groups[0].resolver_outcome
    assert resolver.status == "resolved"
    assert resolver.approvers[0].user_id == sim_data["manager"].id
    assert resolver.matched_unit_id == sim_data["department"].id

    no_fallback_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "unit_manager"}),
        sequence=3,
    )
    result = simulate_workflow(
        make_input(sim_data, no_fallback_version, transaction=child_transaction)
    )
    assert result.status == "blocked"
    assert result.route_outcome == "incomplete"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"
    assert (
        "resolver.no_match",
        "stages[0].approval_groups[0].resolver",
    ) in issue_codes(result)

    missing_unit_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "unit_manager"}),
        sequence=4,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            missing_unit_version,
            transaction=TransactionContext(amount=Decimal("10")),
        )
    )
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "insufficient_context"
    assert (
        "resolver.insufficient_context",
        "stages[0].approval_groups[0].resolver",
    ) in issue_codes(result)

    second_manager = make_user("d43-manager-2@mova.local", "Second Manager")
    add_membership(sim_data["tenant"], sim_data["org"], second_manager)
    assign_unit(
        sim_data["tenant"],
        sim_data["org"],
        second_manager,
        sim_data["department"],
        UnitAssignment.Kind.MANAGER,
    )
    ambiguous = simulate_workflow(make_input(sim_data, exact_version))
    assert ambiguous.status == "blocked"
    assert ambiguous.stages[0].groups[0].resolver_outcome.status == "ambiguous"
    assert (
        "resolver.ambiguous",
        "stages[0].approval_groups[0].resolver",
    ) in issue_codes(ambiguous)


@pytest.mark.django_db
def test_requester_manager_no_match_and_ambiguity(sim_data):
    version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "requester_manager"}),
        sequence=1,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            version,
            requester=RequesterContext(user_id=sim_data["requester_no_manager"].id),
        )
    )
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"
    assert (
        "resolver.no_match",
        "stages[0].approval_groups[0].resolver",
    ) in issue_codes(result)

    second_manager = make_user("d43-manager-3@mova.local", "Third Manager")
    add_membership(sim_data["tenant"], sim_data["org"], second_manager)
    report_to(sim_data["tenant"], sim_data["org"], sim_data["requester"], second_manager)
    result = simulate_workflow(make_input(sim_data, version))
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "ambiguous"
    assert (
        "resolver.ambiguous",
        "stages[0].approval_groups[0].resolver",
    ) in issue_codes(result)


@pytest.mark.django_db
def test_role_holder_and_functional_lead_resolution(sim_data):
    role_version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "finance.approver"}
        ),
        sequence=1,
    )
    result = simulate_workflow(make_input(sim_data, role_version))
    resolver = result.stages[0].groups[0].resolver_outcome
    assert resolver.status == "resolved"
    assert [a.user_id for a in resolver.approvers] == [sim_data["role_holder"].id]

    missing_role = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "missing.role"}
        ),
        sequence=2,
    )
    result = simulate_workflow(make_input(sim_data, missing_role))
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"

    tenant_role = Role.objects.create(
        tenant=sim_data["tenant"],
        organization=None,
        code="tenant.approver",
        name="Tenant approver",
    )
    add_role_assignment(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        role=tenant_role,
        user=sim_data["manager"],
        scope_type=AccessScope.ScopeType.TENANT,
    )
    tenant_role_version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "tenant.approver"}
        ),
        sequence=3,
    )
    result = simulate_workflow(make_input(sim_data, tenant_role_version))
    assert result.stages[0].groups[0].resolver_outcome.status == "resolved"
    assert result.stages[0].groups[0].resolver_outcome.approvers[0].user_id == (
        sim_data["manager"].id
    )

    functional_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "functional_lead"}),
        sequence=4,
    )
    result = simulate_workflow(make_input(sim_data, functional_version))
    assert result.stages[0].groups[0].resolver_outcome.status == "resolved"
    assert result.stages[0].groups[0].resolver_outcome.approvers[0].user_id == (
        sim_data["functional_lead"].id
    )

    no_lead_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "functional_lead"}),
        sequence=5,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            no_lead_version,
            transaction=TransactionContext(
                amount=Decimal("10"), unit_id=sim_data["child"].id
            ),
        )
    )
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"


@pytest.mark.django_db
def test_deferred_and_unsupported_resolvers_are_rejected(sim_data):
    for resolver_type, code in (
        ("authority_holder", "resolver.deferred"),
        ("budget_holder", "resolver.deferred"),
        ("dynamic_expression", "resolver.unsupported"),
    ):
        version = make_version(
            sim_data,
            stage_group_config(resolver={"type": resolver_type}),
        )
        result = simulate_workflow(make_input(sim_data, version))
        assert result.status == "invalid_configuration"
        assert result.route_outcome == "not_started"
        assert (
            code,
            "stages[0].approval_groups[0].resolver.type",
        ) in {(issue.code, issue.path) for issue in result.errors}

    direct = resolve_group_resolver(
        resolver={"type": "authority_holder"},
        tenant_id=sim_data["tenant"].id,
        organization_id=sim_data["org"].id,
        transaction_unit_id=sim_data["department"].id,
        requester_user_id=sim_data["requester"].id,
        as_of=AS_OF,
    )
    assert direct.status == UNSUPPORTED


# --- Context, configuration and isolation ----------------------------------


@pytest.mark.django_db
def test_invalid_configuration_returns_validator_issues_without_writes(sim_data):
    bad_config = {
        "schema_version": 1,
        "stages": [
            stage(
                "approval",
                [
                    group(
                        "manager_group",
                        {"type": "authority_holder"},
                        quorum={"type": "count", "count": 2},
                    )
                ],
                on_reject="auto_approve",
                unknown_field=True,
            )
        ],
    }
    version = WorkflowVersion.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        definition=sim_data["definition"],
        sequence=1,
        configuration=bad_config,
    )
    before = WorkflowVersion.objects.count()
    with CaptureQueriesContext(connection) as captured:
        result = simulate_workflow(make_input(sim_data, version))
    assert len(captured.captured_queries) == 0
    assert result.status == "invalid_configuration"
    assert result.route_outcome == "not_started"
    assert result.stages == ()
    codes = {(issue.code, issue.path) for issue in result.errors}
    assert ("resolver.deferred", "stages[0].approval_groups[0].resolver.type") in codes
    assert ("outcome.invalid", "stages[0].on_reject") in codes
    assert ("field.unknown", "stages[0].unknown_field") in codes
    assert WorkflowVersion.objects.count() == before

    unsupported_schema = make_version(sim_data, stage_group_config(), sequence=2)
    unsupported_schema.configuration["schema_version"] = 2
    unsupported_schema.save()
    result = simulate_workflow(make_input(sim_data, unsupported_schema))
    assert result.status == "invalid_configuration"
    assert ("schema_version.unsupported", "schema_version") in {
        (issue.code, issue.path) for issue in result.errors
    }


@pytest.mark.django_db
def test_missing_invalid_and_mismatched_context(sim_data):
    version = make_version(sim_data, stage_group_config(), sequence=1)

    wrong_tenant = make_input(
        sim_data,
        version,
        tenant_id=sim_data["other_tenant"].id,
    )
    result = simulate_workflow(wrong_tenant)
    assert result.status == "invalid_context"
    assert ("context.organization_not_found", "organization_id") in {
        (issue.code, issue.path) for issue in result.errors
    }

    other_org = make_input(sim_data, version, organization_id=sim_data["other_org"].id)
    result = simulate_workflow(other_org)
    assert result.status == "invalid_context"
    codes = {(issue.code, issue.path) for issue in result.errors}
    assert ("context.definition_not_found", "definition_id") in codes
    assert ("context.version_not_found", "version_id") in codes

    outsider = make_input(
        sim_data,
        version,
        requester=RequesterContext(user_id=sim_data["outsider"].id),
    )
    result = simulate_workflow(outsider)
    assert result.status == "invalid_context"
    assert ("context.requester_not_member", "requester.user_id") in {
        (issue.code, issue.path) for issue in result.errors
    }

    naive = make_input(
        sim_data,
        version,
        as_of=datetime(2026, 1, 15, 12, 0),
    )
    result = simulate_workflow(naive)
    assert result.status == "invalid_context"
    assert ("context.as_of_invalid", "as_of") in {
        (issue.code, issue.path) for issue in result.errors
    }

    result = simulate_workflow(make_input(sim_data, version, schema_version=2))
    assert result.status == "invalid_context"
    assert ("context.schema_version_mismatch", "schema_version") in {
        (issue.code, issue.path) for issue in result.errors
    }

    result = simulate_workflow(make_input(sim_data, version, version_sequence=9))
    assert result.status == "invalid_context"
    assert ("context.version_sequence_mismatch", "version_sequence") in {
        (issue.code, issue.path) for issue in result.errors
    }

    changed = copy.deepcopy(version.configuration)
    changed["stages"][0]["name"] = "Different snapshot"
    result = simulate_workflow(make_input(sim_data, version, configuration=changed))
    assert result.status == "invalid_context"
    assert ("context.configuration_mismatch", "configuration") in {
        (issue.code, issue.path) for issue in result.errors
    }

    bad_amount = make_input(
        sim_data,
        version,
        transaction=TransactionContext(
            amount=float("nan"), unit_id=sim_data["department"].id
        ),
    )
    result = simulate_workflow(bad_amount)
    assert result.status == "invalid_context"
    assert ("context.amount_invalid", "transaction.amount") in {
        (issue.code, issue.path) for issue in result.errors
    }

    string_amount = make_input(
        sim_data,
        version,
        transaction=TransactionContext(
            amount="1000", unit_id=sim_data["department"].id
        ),
    )
    result = simulate_workflow(string_amount)
    assert result.status == "invalid_context"
    assert ("context.amount_invalid", "transaction.amount") in {
        (issue.code, issue.path) for issue in result.errors
    }

    bad_decision = make_input(
        sim_data,
        version,
        decisions={"manager_group": {str(sim_data["manager"].id): "maybe"}},
    )
    result = simulate_workflow(bad_decision)
    assert result.status == "invalid_context"
    assert (
        "decision.invalid",
        f"decisions.manager_group.{sim_data['manager'].id}",
    ) in {
        (issue.code, issue.path) for issue in result.errors
    }

    bad_attempts = make_input(
        sim_data,
        version,
        resubmission_attempts={"approval": -1},
    )
    result = simulate_workflow(bad_attempts)
    assert result.status == "invalid_context"
    assert ("resubmission.attempts_invalid", "resubmission_attempts.approval") in {
        (issue.code, issue.path) for issue in result.errors
    }


@pytest.mark.django_db
def test_tenant_and_organisation_isolation(sim_data):
    version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "unit_manager"}),
        sequence=1,
    )
    foreign_unit = simulate_workflow(
        make_input(
            sim_data,
            version,
            transaction=TransactionContext(
                amount=Decimal("10"), unit_id=sim_data["other_unit"].id
            ),
        )
    )
    assert foreign_unit.status == "blocked"
    assert foreign_unit.stages[0].groups[0].resolver_outcome.status == (
        "insufficient_context"
    )

    other_only_role = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "other.approver"}
        ),
        sequence=2,
    )
    result = simulate_workflow(make_input(sim_data, other_only_role))
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"
    assert result.stages[0].groups[0].resolver_outcome.approvers == ()

    other_line = ReportingLine.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["other_org"],
        user=sim_data["requester_no_manager"],
        manager=sim_data["other_org_user"],
        line_type=ReportingLine.LineType.SOLID,
        status=ReportingLine.Status.ACTIVE,
        valid_from=VALID_FROM,
    )
    assert other_line.organization_id == sim_data["other_org"].id
    manager_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "requester_manager"}),
        sequence=3,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            manager_version,
            requester=RequesterContext(user_id=sim_data["requester_no_manager"].id),
        )
    )
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"


# --- Determinism, side effects and result structure ------------------------


@pytest.mark.django_db
def test_simulation_is_read_only_and_does_not_mutate_input(sim_data):
    version = make_version(
        sim_data,
        [
            stage(
                "line_manager",
                [group("line_manager_group", {"type": "requester_manager"})],
            ),
            stage(
                "finance",
                [
                    group(
                        "finance_group",
                        {"type": "role_holder", "role_code": "finance.approver"},
                        quorum={"type": "all"},
                    )
                ],
            ),
        ],
    )
    simulation_input = make_input(sim_data, version)
    original_configuration = copy.deepcopy(simulation_input.configuration)
    before = {
        "definitions": WorkflowDefinition.objects.count(),
        "versions": WorkflowVersion.objects.count(),
        "unit_assignments": UnitAssignment.objects.count(),
        "reporting_lines": ReportingLine.objects.count(),
        "roles": Role.objects.count(),
        "role_assignments": RoleAssignment.objects.count(),
        "governance": GovernanceChange.objects.count(),
        "audit": AuditEvent.objects.count(),
        "outbox": OutboxEvent.objects.count(),
        "users": User.objects.count(),
        "tenant_memberships": TenantMembership.objects.count(),
        "org_memberships": OrganizationMembership.objects.count(),
    }

    with CaptureQueriesContext(connection) as captured:
        result = simulate_workflow(simulation_input)

    assert result.status == "completed"
    assert result.route_outcome == "approved"
    assert simulation_input.configuration == original_configuration
    statements = [query["sql"].strip().upper() for query in captured.captured_queries]
    assert statements
    assert all(statement.startswith("SELECT") for statement in statements), statements
    assert not any(
        keyword in statement
        for statement in statements
        for keyword in ("INSERT ", "UPDATE ", "DELETE ", "CREATE ", "DROP ")
    )
    after = {
        "definitions": WorkflowDefinition.objects.count(),
        "versions": WorkflowVersion.objects.count(),
        "unit_assignments": UnitAssignment.objects.count(),
        "reporting_lines": ReportingLine.objects.count(),
        "roles": Role.objects.count(),
        "role_assignments": RoleAssignment.objects.count(),
        "governance": GovernanceChange.objects.count(),
        "audit": AuditEvent.objects.count(),
        "outbox": OutboxEvent.objects.count(),
        "users": User.objects.count(),
        "tenant_memberships": TenantMembership.objects.count(),
        "org_memberships": OrganizationMembership.objects.count(),
    }
    assert after == before


@pytest.mark.django_db
def test_result_structure_warnings_errors_and_json_serialization(sim_data):
    version = make_version(
        sim_data,
        [
            stage(
                "approval",
                [group("manager_group", {"type": "requester_manager"})],
            )
        ],
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            version,
            requester=RequesterContext(user_id=sim_data["requester_no_manager"].id),
            decisions={"unknown_group": {"unknown-user": "approve"}},
            resubmission_attempts={"unknown_stage": 1},
        )
    )
    assert result.status == "blocked"
    assert result.route_outcome == "incomplete"
    payload = result.as_dict()
    assert set(payload) == {
        "status",
        "route_outcome",
        "schema_version",
        "definition_id",
        "version_id",
        "version_sequence",
        "as_of",
        "stages",
        "rejection",
        "warnings",
        "errors",
    }
    json.dumps(payload)
    codes = {(issue["code"], issue["path"], issue["severity"]) for issue in payload["warnings"]}
    assert (
        "resolver.no_match",
        "stages[0].approval_groups[0].resolver",
        "warning",
    ) in codes
    assert ("decision.unknown_group", "decisions.unknown_group", "warning") in codes
    assert (
        "resubmission.unknown_stage",
        "resubmission_attempts.unknown_stage",
        "warning",
    ) in codes
    assert payload["errors"] == []
    stage_payload = payload["stages"][0]
    assert stage_payload["groups"][0]["resolver_outcome"]["status"] == "no_match"
    assert stage_payload["groups"][0]["issues"][0]["severity"] == "warning"


@pytest.mark.django_db
def test_decision_values_and_unknown_approver(sim_data):
    version = make_version(sim_data, stage_group_config(), sequence=1)
    result = simulate_workflow(
        make_input(
            sim_data,
            version,
            decisions={"manager_group": {str(sim_data["manager"].id): "approve"}},
        )
    )
    assert result.status == "completed"
    assert result.route_outcome == "approved"
    assert result.stages[0].groups[0].decision_counts == {
        "approve": 1,
        "reject": 0,
        "abstain": 0,
        "explicit": 1,
        "defaulted": 0,
    }

    # An unknown approver is ignored with a warning; the real approver defaults
    # to approve, preserving a deterministic result.
    result = simulate_workflow(
        make_input(
            sim_data,
            version,
            decisions={"manager_group": {"not-an-approver": "reject"}},
        )
    )
    assert result.status == "completed"
    assert result.route_outcome == "approved"
    assert (
        "decision.unknown_approver",
        "stages[0].approval_groups[0].decisions.not-an-approver",
    ) in {(issue.code, issue.path) for issue in result.warnings}
    assert result.stages[0].groups[0].decision_counts["defaulted"] == 1


@pytest.mark.django_db
def test_unit_manager_acting_and_deputy_fallbacks(sim_data):
    acting = make_user("d43-acting@mova.local", "Acting Manager")
    deputy = make_user("d43-deputy@mova.local", "Deputy Manager")
    for user in (acting, deputy):
        add_membership(sim_data["tenant"], sim_data["org"], user)

    acting_unit = make_unit(
        sim_data["tenant"], sim_data["org"], "ACT", "Acting unit", parent=sim_data["root"]
    )
    assign_unit(
        sim_data["tenant"],
        sim_data["org"],
        acting,
        acting_unit,
        UnitAssignment.Kind.ACTING_MANAGER,
    )
    version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "unit_manager"}),
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            version,
            transaction=TransactionContext(amount=Decimal("10"), unit_id=acting_unit.id),
        )
    )
    resolver = result.stages[0].groups[0].resolver_outcome
    assert resolver.status == "resolved"
    assert resolver.matched_kind == "acting_manager"
    assert resolver.approvers[0].user_id == acting.id

    deputy_unit = make_unit(
        sim_data["tenant"], sim_data["org"], "DEP", "Deputy unit", parent=sim_data["root"]
    )
    assign_unit(
        sim_data["tenant"],
        sim_data["org"],
        deputy,
        deputy_unit,
        UnitAssignment.Kind.DEPUTY_MANAGER,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            version,
            transaction=TransactionContext(amount=Decimal("10"), unit_id=deputy_unit.id),
        )
    )
    resolver = result.stages[0].groups[0].resolver_outcome
    assert resolver.status == "resolved"
    assert resolver.matched_kind == "deputy_manager"
    assert resolver.approvers[0].user_id == deputy.id


@pytest.mark.django_db
def test_inactive_or_non_member_approvers_are_not_resolved(sim_data):
    suspended = make_user("d43-suspended@mova.local", "Suspended Manager")
    add_membership(sim_data["tenant"], sim_data["org"], suspended)
    unit = make_unit(
        sim_data["tenant"], sim_data["org"], "SUSP", "Suspended unit", parent=sim_data["root"]
    )
    assign_unit(
        sim_data["tenant"],
        sim_data["org"],
        suspended,
        unit,
        UnitAssignment.Kind.MANAGER,
    )
    version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "unit_manager"}),
    )
    transaction = TransactionContext(amount=Decimal("10"), unit_id=unit.id)

    suspended.is_active = False
    suspended.save(update_fields=["is_active"])
    result = simulate_workflow(
        make_input(sim_data, version, transaction=transaction)
    )
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"

    suspended.is_active = True
    suspended.save(update_fields=["is_active"])
    OrganizationMembership.objects.filter(
        tenant=sim_data["tenant"], organization=sim_data["org"], user=suspended
    ).update(is_active=False)
    result = simulate_workflow(
        make_input(sim_data, version, transaction=transaction)
    )
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"


@pytest.mark.django_db
def test_resolver_invalid_definition_and_context_type_validation(sim_data):
    direct = resolve_group_resolver(
        resolver={"type": "role_holder"},
        tenant_id=sim_data["tenant"].id,
        organization_id=sim_data["org"].id,
        transaction_unit_id=sim_data["department"].id,
        requester_user_id=sim_data["requester"].id,
        as_of=AS_OF,
    )
    assert direct.status == "invalid"

    version = make_version(sim_data, stage_group_config())
    bad_id = make_input(sim_data, version, tenant_id="not-a-uuid")
    result = simulate_workflow(bad_id)
    assert result.status == "invalid_context"
    assert ("context.tenant_id_invalid", "tenant_id") in {
        (issue.code, issue.path) for issue in result.errors
    }

    bad_transaction = SimulationInput(
        tenant_id=sim_data["tenant"].id,
        organization_id=sim_data["org"].id,
        definition_id=sim_data["definition"].id,
        version_id=version.id,
        version_sequence=version.sequence,
        configuration=version.configuration,
        schema_version=1,
        transaction="not-a-transaction",
        requester=RequesterContext(user_id=sim_data["requester"].id),
        as_of=AS_OF,
    )
    result = simulate_workflow(bad_transaction)
    assert result.status == "invalid_context"
    assert ("context.transaction_invalid", "transaction") in {
        (issue.code, issue.path) for issue in result.errors
    }

    bad_decision = make_input(
        sim_data,
        version,
        decisions={"manager_group": {str(sim_data["manager"].id): ["approve"]}},
    )
    result = simulate_workflow(bad_decision)
    assert result.status == "invalid_context"
    assert (
        "decision.invalid",
        f"decisions.manager_group.{sim_data['manager'].id}",
    ) in {(issue.code, issue.path) for issue in result.errors}


@pytest.mark.django_db
def test_composite_conditions_short_circuit_with_missing_operand(sim_data):
    version = make_version(
        sim_data,
        [
            stage(
                "any_match",
                [group("any_group", {"type": "requester_manager"})],
                condition={
                    "any": [
                        {
                            "operand": "transaction.category",
                            "operator": "eq",
                            "value": "IT_EQUIPMENT",
                        },
                        {
                            "operand": "transaction.department",
                            "operator": "eq",
                            "value": "MISSING",
                        },
                    ]
                },
            ),
            stage(
                "all_not_matched",
                [group("all_group", {"type": "requester_manager"})],
                condition={
                    "all": [
                        {
                            "operand": "transaction.amount",
                            "operator": "gt",
                            "value": 5000,
                        },
                        {
                            "operand": "transaction.department",
                            "operator": "eq",
                            "value": "MISSING",
                        },
                    ]
                },
            ),
        ],
    )
    transaction = TransactionContext(
        amount=Decimal("1000"),
        category="IT_EQUIPMENT",
        unit_id=sim_data["department"].id,
    )
    result = simulate_workflow(make_input(sim_data, version, transaction=transaction))
    assert result.status == "completed"
    assert result.route_outcome == "approved"
    assert result.stages[0].condition.status == "matched"
    assert result.stages[1].condition.status == "not_matched"
    assert result.stages[1].status == "skipped"


@pytest.mark.django_db
def test_group_condition_missing_operand_blocks_group(sim_data):
    version = make_version(
        sim_data,
        [
            stage(
                "approval",
                [
                    group(
                        "conditional_group",
                        {"type": "requester_manager"},
                        condition={
                            "operand": "transaction.site",
                            "operator": "eq",
                            "value": "SITE_MAIN",
                        },
                    )
                ],
            )
        ],
    )
    transaction = TransactionContext(amount=Decimal("10"), unit_id=sim_data["department"].id)
    result = simulate_workflow(make_input(sim_data, version, transaction=transaction))
    assert result.status == "blocked"
    assert result.route_outcome == "incomplete"
    assert result.stages[0].groups[0].status == "blocked"
    assert (
        "condition.insufficient_context",
        "stages[0].approval_groups[0].condition",
    ) in issue_codes(result)


@pytest.mark.django_db
def test_effective_dates_and_role_scope_are_respected(sim_data):
    expired_manager = make_user("d43-expired-manager@mova.local", "Expired Manager")
    future_manager = make_user("d43-future-manager@mova.local", "Future Manager")
    expired_reporter = make_user("d43-expired-reporter@mova.local", "Expired Reporter")
    unit_role_user = make_user("d43-unit-role@mova.local", "Unit Role Holder")
    for user in (expired_manager, future_manager, expired_reporter, unit_role_user):
        add_membership(sim_data["tenant"], sim_data["org"], user)

    expired_unit = make_unit(
        sim_data["tenant"],
        sim_data["org"],
        "EXPIRED",
        "Expired unit",
        parent=sim_data["root"],
    )
    UnitAssignment.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        user=expired_manager,
        unit=expired_unit,
        kind=UnitAssignment.Kind.MANAGER,
        status=UnitAssignment.Status.ACTIVE,
        valid_from=VALID_FROM,
        valid_to=AS_OF - timedelta(days=1),
    )
    future_unit = make_unit(
        sim_data["tenant"],
        sim_data["org"],
        "FUTURE",
        "Future unit",
        parent=sim_data["root"],
    )
    UnitAssignment.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        user=future_manager,
        unit=future_unit,
        kind=UnitAssignment.Kind.MANAGER,
        status=UnitAssignment.Status.ACTIVE,
        valid_from=AS_OF + timedelta(days=1),
    )
    unit_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "unit_manager"}),
    )
    for unit in (expired_unit, future_unit):
        result = simulate_workflow(
            make_input(
                sim_data,
                unit_version,
                transaction=TransactionContext(amount=Decimal("10"), unit_id=unit.id),
            )
        )
        assert result.status == "blocked"
        assert result.stages[0].groups[0].resolver_outcome.status == "no_match"

    ReportingLine.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        user=expired_reporter,
        manager=sim_data["manager"],
        line_type=ReportingLine.LineType.SOLID,
        status=ReportingLine.Status.ACTIVE,
        valid_from=VALID_FROM,
        valid_to=AS_OF - timedelta(days=1),
    )
    reporting_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "requester_manager"}),
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            reporting_version,
            requester=RequesterContext(user_id=expired_reporter.id),
        )
    )
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"

    unit_role = Role.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        code="unit.approver",
        name="Unit approver",
    )
    unit_scope = AccessScope.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        scope_type=AccessScope.ScopeType.UNIT,
        unit=sim_data["department"],
        label="unit approver scope",
    )
    RoleAssignment.objects.create(
        tenant=sim_data["tenant"],
        membership=TenantMembership.objects.get(
            tenant=sim_data["tenant"], user=unit_role_user
        ),
        role=unit_role,
        scope=unit_scope,
        status=RoleAssignment.Status.ACTIVE,
        effective_from=VALID_FROM,
    )
    role_version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "unit.approver"}
        ),
    )
    result = simulate_workflow(make_input(sim_data, role_version))
    assert result.status == "blocked"
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"


@pytest.mark.django_db
def test_direct_resolver_rejects_naive_as_of(sim_data):
    result = resolve_group_resolver(
        resolver={"type": "requester_manager"},
        tenant_id=sim_data["tenant"].id,
        organization_id=sim_data["org"].id,
        transaction_unit_id=sim_data["department"].id,
        requester_user_id=sim_data["requester"].id,
        as_of=datetime(2026, 1, 15, 12, 0),
    )
    assert result.status == "invalid"


@pytest.mark.django_db
def test_resolver_edge_rules_dotted_line_archived_role_and_windows(sim_data):
    dotted_user = make_user("d43-dotted@mova.local", "Dotted Reporter")
    add_membership(sim_data["tenant"], sim_data["org"], dotted_user)
    ReportingLine.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        user=dotted_user,
        manager=sim_data["manager"],
        line_type=ReportingLine.LineType.DOTTED,
        status=ReportingLine.Status.ACTIVE,
        valid_from=VALID_FROM,
    )
    reporting_version = make_version(
        sim_data,
        stage_group_config(resolver={"type": "requester_manager"}),
        sequence=1,
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            reporting_version,
            requester=RequesterContext(user_id=dotted_user.id),
        )
    )
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"

    archived_role = Role.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        code="archived.approver",
        name="Archived approver",
        status=Role.Status.ARCHIVED,
    )
    add_role_assignment(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        role=archived_role,
        user=sim_data["role_holder"],
    )
    archived_version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "archived.approver"}
        ),
        sequence=2,
    )
    result = simulate_workflow(make_input(sim_data, archived_version))
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"

    expired_role = Role.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        code="expired.approver",
        name="Expired approver",
    )
    expired_scope = AccessScope.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["org"],
        scope_type=AccessScope.ScopeType.ORGANIZATION,
        label="expired approver scope",
    )
    RoleAssignment.objects.create(
        tenant=sim_data["tenant"],
        membership=TenantMembership.objects.get(
            tenant=sim_data["tenant"], user=sim_data["role_holder"]
        ),
        role=expired_role,
        scope=expired_scope,
        status=RoleAssignment.Status.ACTIVE,
        effective_from=VALID_FROM,
        effective_to=AS_OF - timedelta(days=1),
    )
    expired_version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "expired.approver"}
        ),
        sequence=3,
    )
    result = simulate_workflow(make_input(sim_data, expired_version))
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"

    tenant_role = Role.objects.create(
        tenant=sim_data["tenant"],
        organization=None,
        code="other.scope.approver",
        name="Other scope approver",
    )
    other_org_scope = AccessScope.objects.create(
        tenant=sim_data["tenant"],
        organization=sim_data["other_org"],
        scope_type=AccessScope.ScopeType.ORGANIZATION,
        label="other org scope",
    )
    RoleAssignment.objects.create(
        tenant=sim_data["tenant"],
        membership=TenantMembership.objects.get(
            tenant=sim_data["tenant"], user=sim_data["other_role_holder"]
        ),
        role=tenant_role,
        scope=other_org_scope,
        status=RoleAssignment.Status.ACTIVE,
        effective_from=VALID_FROM,
    )
    other_scope_version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "role_holder", "role_code": "other.scope.approver"}
        ),
        sequence=4,
    )
    result = simulate_workflow(make_input(sim_data, other_scope_version))
    assert result.stages[0].groups[0].resolver_outcome.status == "no_match"


@pytest.mark.django_db
def test_unit_manager_ancestor_fallback_reports_ambiguous_ancestor(sim_data):
    first = make_user("d43-ancestor-a@mova.local", "Ancestor A")
    second = make_user("d43-ancestor-b@mova.local", "Ancestor B")
    for user in (first, second):
        add_membership(sim_data["tenant"], sim_data["org"], user)
    branch = make_unit(
        sim_data["tenant"], sim_data["org"], "BRANCH", "Branch", parent=sim_data["root"]
    )
    leaf = make_unit(
        sim_data["tenant"], sim_data["org"], "LEAF", "Leaf", parent=branch
    )
    for user in (first, second):
        assign_unit(
            sim_data["tenant"], sim_data["org"], user, branch, UnitAssignment.Kind.MANAGER
        )
    version = make_version(
        sim_data,
        stage_group_config(
            resolver={"type": "unit_manager", "ancestor_fallback": True}
        ),
    )
    result = simulate_workflow(
        make_input(
            sim_data,
            version,
            transaction=TransactionContext(amount=Decimal("10"), unit_id=leaf.id),
        )
    )
    assert result.status == "blocked"
    resolver = result.stages[0].groups[0].resolver_outcome
    assert resolver.status == "ambiguous"
    assert resolver.matched_unit_id == branch.id
    assert resolver.approvers == ()
    assert ("resolver.ambiguous", "stages[0].approval_groups[0].resolver") in issue_codes(
        result
    )
