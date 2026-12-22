"""D4.4 organisation-scoped workflow APIs and Tier-2 governance tests."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_permission_catalogue,
    ensure_system_roles,
)
from platform_core.authorization.models import GovernanceChange
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import (
    OrganizationMembership,
    ReportingLine,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant
from platform_core.workflow.governance import WorkflowGovernanceError, retire_workflow_version
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion

VALID_CONFIGURATION = {
    "schema_version": 1,
    "stages": [
        {
            "id": "manager_review",
            "name": "Manager review",
            "approval_groups": [
                {
                    "id": "requester_manager",
                    "resolver": {"type": "requester_manager"},
                    "quorum": {"type": "any"},
                }
            ],
            "on_reject": "reject",
        }
    ],
}


@pytest.fixture()
def d44api(db):
    ensure_permission_catalogue()
    tenant = Tenant.objects.create(name="D4.4 Tenant", slug="d44-tenant")
    org = Organization.objects.create(tenant=tenant, name="D4.4 Org", code="D44ORG")
    other_org = Organization.objects.create(tenant=tenant, name="Other Org", code="D44OTHER")

    def make_user(email, role="member", organizations=(org,)):
        user = User.objects.create_user(email=email, password="test-pass")
        membership = TenantMembership.objects.create(tenant=tenant, user=user, role=role)
        for organization in organizations:
            OrganizationMembership.objects.create(
                tenant=tenant, organization=organization, user=user, role=role
            )
        return user, membership

    owner, owner_tm = make_user("d44-owner@mova.local", "owner")
    checker, checker_tm = make_user("d44-checker@mova.local", "owner")
    member, member_tm = make_user("d44-member@mova.local", "member")
    requester, _ = make_user("d44-requester@mova.local")
    manager, _ = make_user("d44-manager@mova.local")
    outsider, _ = make_user("d44-outsider@mova.local", organizations=(other_org,))

    roles = ensure_system_roles(tenant)
    for membership in (owner_tm, checker_tm):
        ensure_assignment(tenant, membership, roles["owner"], scope_type="tenant")
        ensure_assignment(
            tenant,
            membership,
            roles["owner"],
            scope_type="organization",
            organization=org,
        )
    ensure_assignment(tenant, member_tm, roles["member"], scope_type="tenant")
    ensure_assignment(
        tenant, member_tm, roles["member"], scope_type="organization", organization=org
    )

    ReportingLine.objects.create(
        tenant=tenant,
        organization=org,
        user=requester,
        manager=manager,
        line_type=ReportingLine.LineType.SOLID,
        valid_from=timezone.now() - timedelta(days=2),
        status=ReportingLine.Status.ACTIVE,
        created_by=owner,
    )
    return {
        "tenant": tenant,
        "org": org,
        "other_org": other_org,
        "owner": owner,
        "checker": checker,
        "member": member,
        "requester": requester,
        "manager": manager,
        "outsider": outsider,
    }


def headers(data, organization=None):
    return {"HTTP_X_ORGANIZATION_ID": str((organization or data["org"]).id)}


def simulation_payload(data):
    return {
        "requester_user_id": str(data["requester"].id),
        "as_of": timezone.now().isoformat(),
        "transaction": {},
        "decisions": {},
        "resubmission_attempts": {},
    }


def create_validated_version(client, data, **extra_headers):
    response = client.post(
        "/api/v1/workflows",
        data={
            "code": "REQ_APPROVAL",
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": "Requisition approval",
            "description": "Default approval route",
        },
        content_type="application/json",
        **headers(data),
        **extra_headers,
    )
    assert response.status_code == 201, response.content
    definition = response.json()
    version_id = definition["latest_version"]["id"]

    response = client.patch(
        f"/api/v1/workflow-versions/{version_id}",
        data={"expected_version": 1, "configuration": VALID_CONFIGURATION},
        content_type="application/json",
        **headers(data),
        **extra_headers,
    )
    assert response.status_code == 200, response.content
    response = client.post(
        f"/api/v1/workflow-versions/{version_id}/validate",
        data={"expected_version": 2},
        content_type="application/json",
        **headers(data),
        **extra_headers,
    )
    assert response.status_code == 200, response.content
    return (
        WorkflowDefinition.objects.get(pk=definition["id"]),
        WorkflowVersion.objects.get(pk=version_id),
    )


def propose(client, data, version, action, expected_definition_version, effective_at=None):
    return client.post(
        f"/api/v1/workflow-versions/{version.id}/{action}",
        data={
            "expected_version": version.version,
            "expected_definition_version": expected_definition_version,
            "effective_at": (effective_at or timezone.now() + timedelta(hours=1)).isoformat(),
            "reason": f"Approve {action} for controlled workflow rollout.",
            "simulation": simulation_payload(data),
        },
        content_type="application/json",
        **headers(data),
    )


def approve_and_apply(client, data, change, monkeypatch):
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change['id']}/approve",
        data={"expected_version": change["version"]},
        content_type="application/json",
        **headers(data),
    )
    assert response.status_code == 200, response.content
    approved = response.json()
    assert approved["status"] == GovernanceChange.Status.APPROVED
    future = timezone.now() + timedelta(days=2)
    monkeypatch.setattr("platform_core.api.governance.timezone.now", lambda: future)
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change['id']}/apply",
        data={"expected_version": approved["version"]},
        content_type="application/json",
        **headers(data),
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == GovernanceChange.Status.APPLIED
    return response.json()


@pytest.mark.django_db
def test_workflow_definition_crud_and_organisation_scope(d44api, client):
    client.force_login(d44api["owner"])
    definition, version = create_validated_version(client, d44api)

    response = client.get("/api/v1/workflows", **headers(d44api))
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["results"]] == [str(definition.id)]

    response = client.patch(
        f"/api/v1/workflows/{definition.id}",
        data={"expected_version": definition.version, "name": "Updated approval"},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Updated approval"

    response = client.get(f"/api/v1/workflow-versions/{version.id}/history", **headers(d44api))
    assert response.status_code == 200
    assert response.json()["version"]["id"] == str(version.id)

    response = client.get("/api/v1/workflows", **headers(d44api, d44api["other_org"]))
    assert response.status_code == 403


@pytest.mark.django_db
def test_workflow_api_read_permission_and_manage_denial(d44api, client):
    client.force_login(d44api["member"])
    response = client.get("/api/v1/workflows", **headers(d44api))
    assert response.status_code == 200
    response = client.post(
        "/api/v1/workflows",
        data={
            "code": "MEMBER_ROUTE",
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": "Member route",
        },
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 403

    client.force_login(d44api["outsider"])
    response = client.get("/api/v1/workflows", **headers(d44api))
    assert response.status_code == 403


@pytest.mark.django_db
def test_simulation_publish_maker_checker_and_future_effective_apply(d44api, client, monkeypatch):
    client.force_login(d44api["owner"])
    definition, version = create_validated_version(client, d44api)

    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=simulation_payload(d44api),
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["route_outcome"] == "approved"

    effective_at = timezone.now() + timedelta(hours=1)
    response = propose(client, d44api, version, "publish", definition.version, effective_at)
    assert response.status_code == 202, response.content
    change = response.json()
    assert change["status"] == GovernanceChange.Status.PENDING
    assert change["preview"]["in_flight_instances_affected"] == 0
    assert change["preview"]["simulation"]["configuration_sha256"]
    assert change["preview"]["simulation"]["input_sha256"]

    response = client.post(
        f"/api/v1/authorization/governance-changes/{change['id']}/approve",
        data={"expected_version": change["version"]},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 403
    assert WorkflowVersion.objects.get(pk=version.id).status == WorkflowVersion.Status.VALIDATED

    client.force_login(d44api["checker"])
    applied = approve_and_apply(client, d44api, change, monkeypatch)
    assert applied["status"] == GovernanceChange.Status.APPLIED
    version.refresh_from_db()
    assert version.status == WorkflowVersion.Status.PUBLISHED
    assert version.published_by_id == d44api["checker"].id
    assert AuditEvent.objects.filter(
        tenant=d44api["tenant"], action="workflow.version.published"
    ).exists()
    assert OutboxEvent.objects.filter(
        tenant=d44api["tenant"], event_type="workflow.version.published"
    ).exists()


@pytest.mark.django_db
def test_activation_replaces_active_version_and_t1_withdrawal_retires_it(
    d44api, client, monkeypatch
):
    client.force_login(d44api["owner"])
    definition, version1 = create_validated_version(client, d44api)
    publish_change = propose(client, d44api, version1, "publish", definition.version)
    assert publish_change.status_code == 202, publish_change.content
    client.force_login(d44api["checker"])
    approve_and_apply(client, d44api, publish_change.json(), monkeypatch)

    version1.refresh_from_db()
    definition.refresh_from_db()
    client.force_login(d44api["owner"])
    response = client.post(
        f"/api/v1/workflow-versions/{version1.id}/retire",
        data={"expected_version": version1.version, "reason": "Attempted Tier-1 retirement."},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 409
    activate_change = propose(client, d44api, version1, "activate", definition.version)
    assert activate_change.status_code == 202, activate_change.content
    client.force_login(d44api["checker"])
    approve_and_apply(client, d44api, activate_change.json(), monkeypatch)
    version1.refresh_from_db()
    definition.refresh_from_db()
    assert version1.status == WorkflowVersion.Status.ACTIVE

    response = client.post(
        f"/api/v1/workflows/{definition.id}/versions",
        data={"expected_definition_version": definition.version},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 201, response.content
    version2_id = response.json()["id"]
    version2 = WorkflowVersion.objects.get(pk=version2_id)

    response = client.post(
        f"/api/v1/workflow-versions/{version2.id}/validate",
        data={"expected_version": version2.version},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    version2.refresh_from_db()
    definition.refresh_from_db()

    client.force_login(d44api["owner"])
    publish2 = propose(client, d44api, version2, "publish", definition.version)
    assert publish2.status_code == 202, publish2.content
    client.force_login(d44api["checker"])
    approve_and_apply(client, d44api, publish2.json(), monkeypatch)
    version2.refresh_from_db()
    definition.refresh_from_db()

    client.force_login(d44api["owner"])
    activate2 = propose(client, d44api, version2, "activate", definition.version)
    assert activate2.status_code == 202, activate2.content
    client.force_login(d44api["checker"])
    approve_and_apply(client, d44api, activate2.json(), monkeypatch)
    version1.refresh_from_db()
    version2.refresh_from_db()
    assert version1.status == WorkflowVersion.Status.RETIRED
    assert version2.status == WorkflowVersion.Status.ACTIVE

    client.force_login(d44api["owner"])
    response = client.post(
        f"/api/v1/workflow-versions/{version2.id}/withdraw",
        data={"expected_version": version2.version, "reason": "Withdraw after policy review."},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    version2.refresh_from_db()
    assert version2.status == WorkflowVersion.Status.RETIRED
    assert not WorkflowVersion.objects.filter(
        definition=definition, status=WorkflowVersion.Status.ACTIVE
    ).exists()
    assert AuditEvent.objects.filter(
        tenant=d44api["tenant"], action="workflow.version.retired"
    ).exists()
    assert OutboxEvent.objects.filter(
        tenant=d44api["tenant"], event_type="workflow.version.retired"
    ).exists()

    definition.refresh_from_db()
    response = client.post(
        f"/api/v1/workflows/{definition.id}/versions",
        data={"expected_definition_version": definition.version},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 201, response.content
    assert response.json()["configuration"] == version2.configuration
    assert response.json()["status"] == WorkflowVersion.Status.DRAFT


@pytest.mark.django_db
def test_invalid_simulation_cannot_be_submitted_for_publication(d44api, client):
    client.force_login(d44api["owner"])
    definition, version = create_validated_version(client, d44api)
    malformed = simulation_payload(d44api)
    malformed["decisions"] = {"manager_review": {"not-a-user-id": "approve"}}
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=malformed,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 400

    malformed = simulation_payload(d44api)
    malformed["decisions"] = {"manager_review": {str(d44api["manager"].id): ["approve"]}}
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=malformed,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 400

    malformed = simulation_payload(d44api)
    malformed["as_of"] = "2026-12-20T18:00:00"
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=malformed,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 400

    ReportingLine.objects.filter(
        tenant=d44api["tenant"], organization=d44api["org"], user=d44api["requester"]
    ).delete()

    naive_proposal = {
        "expected_version": version.version,
        "expected_definition_version": definition.version,
        "effective_at": "2026-12-20T18:00:00",
        "reason": "Timezone validation test.",
        "simulation": simulation_payload(d44api),
    }
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/publish",
        data=naive_proposal,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 400

    response = propose(client, d44api, version, "publish", definition.version)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "simulation_required"
    assert not GovernanceChange.objects.filter(
        target_type="workflow_version", target_id=str(version.id)
    ).exists()

@pytest.mark.django_db
def test_duplicate_workflow_code_returns_409_and_preserves_transaction(d44api, client, monkeypatch):
    client.force_login(d44api["owner"])
    response = client.post(
        "/api/v1/workflows",
        data={
            "code": "DUP_CODE",
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": "Original definition",
        },
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 201, response.content

    response = client.post(
        "/api/v1/workflows",
        data={
            "code": "DUP_CODE",
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": "Duplicate definition",
        },
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "duplicate_code"
    assert WorkflowDefinition.objects.filter(code="DUP_CODE").count() == 1
    assert WorkflowVersion.objects.filter(definition__code="DUP_CODE").count() == 1

    # Simulate a concurrent insert that bypasses the application pre-check and
    # trips the database unique constraint. The savepoint must keep the outer
    # transaction usable and the endpoint must still return a clean 409.
    real_manager = WorkflowDefinition.objects

    class RaceManager:
        def filter(self, *args, **kwargs):
            if {"tenant", "organization", "code"} <= set(kwargs):
                class EmptyQuerySet:
                    def exists(self):
                        return False

                return EmptyQuerySet()
            return real_manager.filter(*args, **kwargs)

        def create(self, *args, **kwargs):
            return real_manager.create(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(WorkflowDefinition, "objects", RaceManager())
        response = client.post(
            "/api/v1/workflows",
            data={
                "code": "DUP_CODE",
                "domain": "procurement",
                "transaction_type": "requisition",
                "name": "Racing duplicate definition",
            },
            content_type="application/json",
            **headers(d44api),
        )
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "duplicate_code"
    assert WorkflowDefinition.objects.filter(code="DUP_CODE").count() == 1
    assert WorkflowVersion.objects.filter(definition__code="DUP_CODE").count() == 1

    response = client.post(
        "/api/v1/workflows",
        data={
            "code": "UNIQUE_CODE",
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": "Another definition",
        },
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 201, response.content


@pytest.mark.django_db
def test_retire_and_withdraw_require_a_non_blank_string_reason(
    d44api, client, monkeypatch
):
    client.force_login(d44api["owner"])
    definition, version = create_validated_version(client, d44api)

    for payload in (
        {"expected_version": version.version},
        {"expected_version": version.version, "reason": ""},
        {"expected_version": version.version, "reason": "   "},
        {"expected_version": version.version, "reason": ["not", "a", "string"]},
        {"expected_version": version.version, "reason": None},
        {"reason": "Missing expected version."},
    ):
        response = client.post(
            f"/api/v1/workflow-versions/{version.id}/retire",
            data=payload,
            content_type="application/json",
            **headers(d44api),
        )
        assert response.status_code == 400, (payload, response.content)

    version.refresh_from_db()
    assert version.status == WorkflowVersion.Status.VALIDATED
    assert version.retired_at is None

    with pytest.raises(WorkflowGovernanceError) as excinfo:
        retire_workflow_version(
            version_id=version.id,
            tenant=d44api["tenant"],
            organization=d44api["org"],
            actor=d44api["owner"],
            expected_version=version.version,
            reason=123,
        )
    assert excinfo.value.code == "reason_required"
    assert excinfo.value.status == 400

    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/retire",
        data={"expected_version": version.version, "reason": "Draft no longer needed."},
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    version.refresh_from_db()
    assert version.status == WorkflowVersion.Status.RETIRED
    definition.refresh_from_db()
    created = client.post(
        f"/api/v1/workflows/{definition.id}/versions",
        data={"expected_definition_version": definition.version},
        content_type="application/json",
        **headers(d44api),
    )
    assert created.status_code == 201, created.content
    definition.refresh_from_db()
    draft = WorkflowVersion.objects.get(pk=created.json()["id"])
    validated = client.post(
        f"/api/v1/workflow-versions/{draft.id}/validate",
        data={"expected_version": draft.version},
        content_type="application/json",
        **headers(d44api),
    )
    assert validated.status_code == 200, validated.content
    draft.refresh_from_db()
    publish = propose(client, d44api, draft, "publish", definition.version)
    assert publish.status_code == 202, publish.content
    client.force_login(d44api["checker"])
    approve_and_apply(client, d44api, publish.json(), monkeypatch)
    definition.refresh_from_db()
    draft.refresh_from_db()
    client.force_login(d44api["owner"])
    activate = propose(client, d44api, draft, "activate", definition.version)
    assert activate.status_code == 202, activate.content
    client.force_login(d44api["checker"])
    approve_and_apply(client, d44api, activate.json(), monkeypatch)
    draft.refresh_from_db()
    assert draft.status == WorkflowVersion.Status.ACTIVE
    client.force_login(d44api["owner"])
    for payload in (
        {"expected_version": draft.version},
        {"expected_version": draft.version, "reason": "   "},
        {"expected_version": draft.version, "reason": {"text": "x"}},
    ):
        response = client.post(
            f"/api/v1/workflow-versions/{draft.id}/withdraw",
            data=payload,
            content_type="application/json",
            **headers(d44api),
        )
        assert response.status_code == 400, (payload, response.content)
    draft.refresh_from_db()
    assert draft.status == WorkflowVersion.Status.ACTIVE


@pytest.mark.django_db
def test_simulation_decisions_normalise_approver_uuid_keys(d44api, client):
    client.force_login(d44api["owner"])
    _, version = create_validated_version(client, d44api)

    payload = simulation_payload(d44api)
    payload["decisions"] = {
        "requester_manager": {str(d44api["manager"].id).upper(): "approve"},
    }
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=payload,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["route_outcome"] == "approved"
    group = body["stages"][0]["groups"][0]
    assert group["decision_counts"] == {
        "approve": 1,
        "reject": 0,
        "abstain": 0,
        "explicit": 1,
        "defaulted": 0,
    }

    # A braced uppercase UUID in the payload must resolve to the same approver.
    braced = "{" + str(d44api["manager"].id).upper() + "}"
    payload = simulation_payload(d44api)
    payload["decisions"] = {"requester_manager": {braced: "approve"}}
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=payload,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    assert response.json()["route_outcome"] == "approved"

    duplicate = {
        str(d44api["manager"].id): "approve",
        str(d44api["manager"].id).upper(): "reject",
    }
    payload = simulation_payload(d44api)
    payload["decisions"] = {"requester_manager": duplicate}
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=payload,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 400, response.content

    payload = simulation_payload(d44api)
    payload["decisions"] = {"requester_manager": {"not-a-user-id": "approve"}}
    response = client.post(
        f"/api/v1/workflow-versions/{version.id}/simulate",
        data=payload,
        content_type="application/json",
        **headers(d44api),
    )
    assert response.status_code == 400, response.content


@pytest.mark.django_db
def test_governance_queue_filters_validate_and_narrow_results(d44api, client, monkeypatch):
    client.force_login(d44api["owner"])
    definition, version = create_validated_version(client, d44api)
    publish = propose(client, d44api, version, "publish", definition.version)
    assert publish.status_code == 202, publish.content
    publish_change = publish.json()
    client.force_login(d44api["checker"])
    approve_and_apply(client, d44api, publish_change, monkeypatch)

    version.refresh_from_db()
    definition.refresh_from_db()
    client.force_login(d44api["owner"])
    activate = propose(client, d44api, version, "activate", definition.version)
    assert activate.status_code == 202, activate.content
    activate_change = activate.json()

    client.force_login(d44api["owner"])
    response = client.get(
        "/api/v1/authorization/governance-changes",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    all_ids = {row["id"] for row in response.json()["results"]}
    assert {publish_change["id"], activate_change["id"]} <= all_ids

    response = client.get(
        "/api/v1/authorization/governance-changes?change_type=workflow_publish",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    assert {row["id"] for row in response.json()["results"]} == {publish_change["id"]}
    assert {row["change_type"] for row in response.json()["results"]} == {"workflow_publish"}

    response = client.get(
        "/api/v1/authorization/governance-changes"
        "?change_type=workflow_publish&change_type=workflow_activate",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    filtered = response.json()["results"]
    assert {row["id"] for row in filtered} == {publish_change["id"], activate_change["id"]}
    assert {row["change_type"] for row in filtered} == {
        "workflow_publish",
        "workflow_activate",
    }

    response = client.get(
        f"/api/v1/authorization/governance-changes?organization_id={d44api['org'].id}",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    assert {row["id"] for row in response.json()["results"]} == {
        publish_change["id"],
        activate_change["id"],
    }

    response = client.get(
        f"/api/v1/authorization/governance-changes?organization_id={d44api['other_org'].id}",
        **headers(d44api),
    )
    assert response.status_code == 200, response.content
    assert response.json()["results"] == []

    response = client.get(
        "/api/v1/authorization/governance-changes?organization_id=not-a-uuid",
        **headers(d44api),
    )
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "validation_error"

    response = client.get(
        "/api/v1/authorization/governance-changes?change_type=not_a_type",
        **headers(d44api),
    )
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "validation_error"
