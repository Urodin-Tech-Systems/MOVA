"""D4.4 PostgreSQL API/governance evidence against the disposable validation DB.

These tests exercise the real Django request stack as the restricted ``mova_app``
runtime role with FORCE RLS, tenant/organisation middleware and PostgreSQL
transactions. They are gated and must only target a seeded disposable
``mova_validation*`` database (scenario v1), never SQLite and never a
persistent development database.

Run manually after provisioning ``mova_validation_d44api``:

    RUN_D44_PG_API=1 TEST_DATABASE_URL=<mova_app URL for mova_validation_d44api> \
        uv run pytest tests/integration/test_d4_4_workflow_api_pg.py -q

The fixture does not use pytest-django's ``db`` fixture, so no test database is
created and the existing seeded database is used as-is with unique codes per run.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import timedelta
from urllib.parse import urlparse

import pytest
from django.db import connections
from django.test import Client
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.authorization.models import GovernanceChange
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import User
from platform_core.tenants.context import tenant_context
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion

RUN_PG_API = os.environ.get("RUN_D44_PG_API") == "1"
APP_URL = os.environ.get("TEST_DATABASE_URL", "")

if not RUN_PG_API or not APP_URL:
    pytest.skip(
        "Requires RUN_D44_PG_API=1 and TEST_DATABASE_URL for a disposable validation DB",
        allow_module_level=True,
    )

_db_name = urlparse(APP_URL).path.lstrip("/")
if not _db_name.startswith("mova_validation"):
    raise RuntimeError(
        f"Refusing to run D4.4 PostgreSQL API tests against non-validation database {_db_name!r}"
    )

pytestmark = pytest.mark.rls

_NS = uuid.UUID("6d6f7661-7661-7661-7661-76616c696461")


def _sid(key: str) -> uuid.UUID:
    return uuid.uuid5(_NS, f"validation-v1/{key}")


ALPHA_ID = _sid("tenant:alpha")
BETA_ID = _sid("tenant:beta")
HQ_ID = _sid("org:alpha-hq")
LAB_ID = _sid("org:alpha-lab")
BETA_HQ_ID = _sid("org:beta-hq")


def _configuration() -> dict:
    return {
        "schema_version": 1,
        "stages": [
            {
                "id": "owner_review",
                "name": "Owner review",
                "approval_groups": [
                    {
                        "id": "owner_group",
                        "resolver": {"type": "role_holder", "role_code": "owner"},
                        "quorum": {"type": "any"},
                    }
                ],
                "on_reject": "reject",
            }
        ],
    }


@pytest.fixture(scope="module")
def pg(django_db_blocker):
    with django_db_blocker.unblock():
        users = {
            key: User.objects.get(email=f"validation.{key}@validation.local")
            for key in (
                "admin",
                "checker",
                "reader",
                "outsider",
                "beta-admin",
                "beta-member",
            )
        }
        yield {
            "admin": users["admin"],
            "checker": users["checker"],
            "reader": users["reader"],
            "outsider": users["outsider"],
            "beta_admin": users["beta-admin"],
            "beta_member": users["beta-member"],
        }
        connections.close_all()


def _call(client, user, method, path, body=None, org_id=None, tenant_id=None):
    client.force_login(user)
    headers = {}
    if org_id is not None:
        headers["HTTP_X_ORGANIZATION_ID"] = str(org_id)
    if tenant_id is not None:
        headers["HTTP_X_TENANT_ID"] = str(tenant_id)
    fn = getattr(client, method.lower())
    if method == "GET":
        return fn(path, **headers)
    return fn(path, data=body or {}, content_type="application/json", **headers)


def _unique_code() -> str:
    return f"D44PG_{uuid.uuid4().hex[:10].upper()}"


def _create_validated_version(client, data, org_id=HQ_ID) -> dict:
    code = _unique_code()
    response = _call(
        client,
        data["admin"],
        "POST",
        "/api/v1/workflows",
        {
            "code": code,
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": f"Validation workflow {code}",
            "description": "PostgreSQL API evidence",
        },
        org_id=org_id,
    )
    assert response.status_code == 201, response.content
    definition = response.json()
    version_id = definition["latest_version"]["id"]
    response = _call(
        client,
        data["admin"],
        "PATCH",
        f"/api/v1/workflow-versions/{version_id}",
        {"expected_version": 1, "configuration": _configuration()},
        org_id=org_id,
    )
    assert response.status_code == 200, response.content
    assert response.json()["schema_version"] == 1
    response = _call(
        client,
        data["admin"],
        "POST",
        f"/api/v1/workflow-versions/{version_id}/validate",
        {"expected_version": response.json()["version"]},
        org_id=org_id,
    )
    assert response.status_code == 200, response.content
    return {
        "code": code,
        "definition_id": definition["id"],
        "version_id": version_id,
        "validated": response.json(),
    }


def _simulation_payload(data, decisions=None, as_of=None) -> dict:
    return {
        "requester_user_id": str(data["admin"].id),
        "as_of": (as_of or timezone.now()).isoformat(),
        "transaction": {},
        "decisions": decisions or {},
        "resubmission_attempts": {},
    }


def _propose(
    client,
    data,
    created,
    action,
    *,
    effective_at=None,
    decisions=None,
    org_id=HQ_ID,
):
    definition = _call(
        client, data["admin"], "GET", f"/api/v1/workflows/{created['definition_id']}", org_id=org_id
    )
    assert definition.status_code == 200, definition.content
    version = _call(
        client,
        data["admin"],
        "GET",
        f"/api/v1/workflow-versions/{created['version_id']}",
        org_id=org_id,
    )
    assert version.status_code == 200, version.content
    return _call(
        client,
        data["admin"],
        "POST",
        f"/api/v1/workflow-versions/{created['version_id']}/{action}",
        {
            "expected_version": version.json()["version"],
            "expected_definition_version": definition.json()["version"],
            "effective_at": (effective_at or timezone.now() + timedelta(hours=1)).isoformat(),
            "reason": f"Approve {action} for controlled rollout.",
            "simulation": _simulation_payload(data, decisions=decisions),
        },
        org_id=org_id,
    )


def _approve(client, user, change, org_id=HQ_ID):
    return _call(
        client,
        user,
        "POST",
        f"/api/v1/authorization/governance-changes/{change['id']}/approve",
        {"expected_version": change["version"]},
        org_id=org_id,
    )


def _apply(client, user, change, org_id=HQ_ID):
    return _call(
        client,
        user,
        "POST",
        f"/api/v1/authorization/governance-changes/{change['id']}/apply",
        {"expected_version": change["version"]},
        org_id=org_id,
    )


def _approve_and_apply_future(pg, client, change, monkeypatch):
    approved = _approve(client, pg["checker"], change)
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == GovernanceChange.Status.APPROVED
    future = timezone.now() + timedelta(days=2)
    with monkeypatch.context() as patch:
        patch.setattr("platform_core.api.governance.timezone.now", lambda: future)
        applied = _apply(client, pg["checker"], approved.json())
    assert applied.status_code == 200, applied.content
    assert applied.json()["status"] == GovernanceChange.Status.APPLIED
    return applied.json()


def test_pg_organisation_scope_rls_and_cross_tenant_denial(pg):
    client = Client()
    created = _create_validated_version(client, pg)
    definition_id = created["definition_id"]
    version_id = created["version_id"]

    # Duplicate code in the same organisation returns a clean conflict.
    duplicate = _call(
        client,
        pg["admin"],
        "POST",
        "/api/v1/workflows",
        {
            "code": created["code"],
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": "Duplicate attempt",
        },
        org_id=HQ_ID,
    )
    assert duplicate.status_code == 409, duplicate.content
    assert duplicate.json()["error"]["code"] == "duplicate_code"

    listing = _call(client, pg["admin"], "GET", "/api/v1/workflows", org_id=HQ_ID)
    assert listing.status_code == 200, listing.content
    rows = {row["id"]: row for row in listing.json()["results"]}
    assert definition_id in rows
    assert rows[definition_id]["organization_id"] == str(HQ_ID)

    # Database-level RLS visibility as mova_app under explicit PostgreSQL contexts.
    with tenant_context(ALPHA_ID, HQ_ID):
        assert WorkflowDefinition.objects.filter(id=definition_id).exists()
        assert WorkflowVersion.objects.filter(id=version_id).exists()
        assert (
            WorkflowDefinition.objects.get(id=definition_id).organization_id == HQ_ID
        )
    with tenant_context(ALPHA_ID, LAB_ID):
        assert not WorkflowDefinition.objects.filter(id=definition_id).exists()
        assert not WorkflowVersion.objects.filter(id=version_id).exists()
    with tenant_context(ALPHA_ID):
        assert not WorkflowDefinition.objects.filter(id=definition_id).exists()
        assert not WorkflowVersion.objects.filter(id=version_id).exists()
    with tenant_context(BETA_ID, BETA_HQ_ID):
        assert not WorkflowDefinition.objects.filter(id=definition_id).exists()
    with tenant_context(None):
        assert not WorkflowDefinition.objects.filter(id=definition_id).exists()

    # An organisation selector outside the administrator's memberships is denied.
    assert _call(client, pg["admin"], "GET", "/api/v1/workflows", org_id=LAB_ID).status_code == 403
    assert (
        _call(
            client,
            pg["admin"],
            "POST",
            "/api/v1/workflows",
            {
                "code": _unique_code(),
                "domain": "procurement",
                "transaction_type": "requisition",
                "name": "Wrong organisation",
            },
            org_id=LAB_ID,
        ).status_code
        == 403
    )
    assert (
        _call(
            client,
            pg["admin"],
            "PATCH",
            f"/api/v1/workflow-versions/{version_id}",
            {"expected_version": 1, "configuration": {}},
            org_id=LAB_ID,
        ).status_code
        == 403
    )
    # Cross-tenant selectors fail closed and never reveal another tenant's rows.
    assert (
        _call(
            client, pg["admin"], "GET", "/api/v1/workflows", tenant_id=BETA_ID, org_id=HQ_ID
        ).status_code
        == 403
    )

    beta_list = _call(client, pg["beta_admin"], "GET", "/api/v1/workflows", org_id=BETA_HQ_ID)
    assert beta_list.status_code == 200, beta_list.content
    assert definition_id not in {row["id"] for row in beta_list.json()["results"]}
    assert (
        _call(
            client,
            pg["beta_admin"],
            "GET",
            f"/api/v1/workflow-versions/{version_id}",
            org_id=BETA_HQ_ID,
        ).status_code
        == 404
    )
    assert (
        _call(
            client,
            pg["beta_admin"],
            "GET",
            "/api/v1/workflows",
            tenant_id=ALPHA_ID,
            org_id=HQ_ID,
        ).status_code
        == 403
    )
    assert (
        _call(
            client,
            pg["beta_admin"],
            "GET",
            "/api/v1/workflows",
            org_id=HQ_ID,
        ).status_code
        == 403
    )

    # Outsider has a member assignment only in LAB and no HQ workflow authority.
    lab_list = _call(client, pg["outsider"], "GET", "/api/v1/workflows", org_id=LAB_ID)
    assert lab_list.status_code == 200, lab_list.content
    assert definition_id not in {row["id"] for row in lab_list.json()["results"]}
    assert _call(client, pg["outsider"], "GET", "/api/v1/workflows", org_id=HQ_ID).status_code == 403
    assert (
        _call(
            client,
            pg["outsider"],
            "POST",
            "/api/v1/workflows",
            {
                "code": _unique_code(),
                "domain": "procurement",
                "transaction_type": "requisition",
                "name": "Outsider attempt",
            },
            org_id=LAB_ID,
        ).status_code
        == 403
    )


def test_pg_read_vs_manage_and_missing_organisation_context(pg):
    client = Client()
    created = _create_validated_version(client, pg)
    version_id = created["version_id"]

    # reader's custom organisation role has no workflow permission.
    assert _call(client, pg["reader"], "GET", "/api/v1/workflows", org_id=HQ_ID).status_code == 403
    assert (
        _call(
            client,
            pg["reader"],
            "POST",
            "/api/v1/workflows",
            {
                "code": _unique_code(),
                "domain": "procurement",
                "transaction_type": "requisition",
                "name": "Reader attempt",
            },
            org_id=HQ_ID,
        ).status_code
        == 403
    )
    assert (
        _call(
            client,
            pg["reader"],
            "POST",
            f"/api/v1/workflow-versions/{version_id}/simulate",
            _simulation_payload(pg),
            org_id=HQ_ID,
        ).status_code
        == 403
    )

    # System member role grants read but not manage.
    member_list = _call(client, pg["beta_member"], "GET", "/api/v1/workflows", org_id=BETA_HQ_ID)
    assert member_list.status_code == 200, member_list.content
    assert (
        _call(
            client,
            pg["beta_member"],
            "POST",
            "/api/v1/workflows",
            {
                "code": _unique_code(),
                "domain": "procurement",
                "transaction_type": "requisition",
                "name": "Member attempt",
            },
            org_id=BETA_HQ_ID,
        ).status_code
        == 403
    )
    assert (
        _call(
            client,
            pg["beta_member"],
            "POST",
            f"/api/v1/workflow-versions/{version_id}/simulate",
            _simulation_payload(pg),
            org_id=BETA_HQ_ID,
        ).status_code
        in {403, 404}
    )

    # Commands require an explicit organisation context; admin has only HQ.
    missing_org = _call(
        client,
        pg["admin"],
        "POST",
        "/api/v1/workflows",
        {
            "code": _unique_code(),
            "domain": "procurement",
            "transaction_type": "requisition",
            "name": "Missing organisation context",
        },
    )
    assert missing_org.status_code in {400, 403}, missing_org.content
    assert not WorkflowDefinition.objects.filter(
        tenant_id=ALPHA_ID, code__startswith="D44PG_"
    ).exclude(id=created["definition_id"]).filter(name="Missing organisation context").exists()


def test_pg_publish_maker_checker_future_effective_and_audit_outbox(pg, monkeypatch):
    client = Client()
    created = _create_validated_version(client, pg)
    version_id = created["version_id"]

    noncanonical = {
        "owner_group": {str(pg["checker"].id).upper(): "approve"},
    }
    response = _call(
        client,
        pg["admin"],
        "POST",
        f"/api/v1/workflow-versions/{version_id}/simulate",
        _simulation_payload(pg, decisions=noncanonical),
        org_id=HQ_ID,
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["route_outcome"] == "approved"
    group = body["stages"][0]["groups"][0]
    assert group["decision_counts"]["approve"] == 1
    assert group["decision_counts"]["explicit"] == 1

    duplicate = {
        str(pg["checker"].id): "approve",
        str(pg["checker"].id).upper(): "reject",
    }
    response = _call(
        client,
        pg["admin"],
        "POST",
        f"/api/v1/workflow-versions/{version_id}/simulate",
        _simulation_payload(pg, decisions={"owner_group": duplicate}),
        org_id=HQ_ID,
    )
    assert response.status_code == 400, response.content

    effective_at = timezone.now() + timedelta(hours=1)
    decisions = {"owner_group": {str(pg["checker"].id): "approve"}}
    proposed = _propose(
        client,
        pg,
        created,
        "publish",
        effective_at=effective_at,
        decisions=decisions,
    )
    assert proposed.status_code == 202, proposed.content
    change = proposed.json()
    assert change["change_type"] == "workflow_publish"
    assert change["status"] == GovernanceChange.Status.PENDING
    preview = change["preview"]
    assert preview["in_flight_instances_affected"] == 0
    assert preview["simulation"]["configuration_sha256"]
    assert preview["simulation"]["input_sha256"]
    assert str(pg["checker"].id) not in json.dumps(preview)

    with tenant_context(ALPHA_ID, HQ_ID):
        stored = GovernanceChange.objects.get(id=change["id"])
        assert stored.organization_id == HQ_ID
        assert stored.maker_id == pg["admin"].id
        assert stored.checker_id is None
        assert stored.status == GovernanceChange.Status.PENDING

    # Maker cannot approve their own proposal.
    self_approve = _approve(client, pg["admin"], change)
    assert self_approve.status_code == 403, self_approve.content
    assert self_approve.json()["error"]["code"] == "maker_checker_violation"

    # Another tenant's administrator cannot act on the alpha change.
    cross_tenant = _approve(client, pg["beta_admin"], change, org_id=BETA_HQ_ID)
    assert cross_tenant.status_code == 404, cross_tenant.content

    approved = _approve(client, pg["checker"], change)
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == GovernanceChange.Status.APPROVED
    with tenant_context(ALPHA_ID, HQ_ID):
        assert (
            WorkflowVersion.objects.get(id=version_id).status == WorkflowVersion.Status.VALIDATED
        )

    early_apply = _apply(client, pg["checker"], approved.json())
    assert early_apply.status_code == 409, early_apply.content
    assert early_apply.json()["error"]["code"] == "not_yet_effective"

    future = timezone.now() + timedelta(days=2)
    with monkeypatch.context() as patch:
        patch.setattr("platform_core.api.governance.timezone.now", lambda: future)
        applied = _apply(client, pg["checker"], approved.json())
    assert applied.status_code == 200, applied.content
    assert applied.json()["status"] == GovernanceChange.Status.APPLIED

    with tenant_context(ALPHA_ID, HQ_ID):
        version = WorkflowVersion.objects.get(id=version_id)
        definition = WorkflowDefinition.objects.get(id=created["definition_id"])
        assert version.status == WorkflowVersion.Status.PUBLISHED
        assert version.published_by_id == pg["checker"].id
        assert version.activated_by_id is None
        assert definition.version == 2
        assert AuditEvent.objects.filter(
            tenant_id=ALPHA_ID,
            action="workflow.version.published",
            actor_id=pg["checker"].id,
            target_id=version.id,
        ).exists()
        assert OutboxEvent.objects.filter(
            tenant_id=ALPHA_ID,
            event_type="workflow.version.published",
            aggregate_id=version.id,
        ).exists()
    with tenant_context(ALPHA_ID, LAB_ID):
        assert not WorkflowVersion.objects.filter(id=version_id).exists()


def test_pg_activation_replacement_withdrawal_and_restore(pg, monkeypatch):
    client = Client()
    decisions = {"owner_group": {str(pg["checker"].id): "approve"}}

    v1 = _create_validated_version(client, pg)
    publish1 = _propose(client, pg, v1, "publish", decisions=decisions)
    assert publish1.status_code == 202, publish1.content
    _approve_and_apply_future(pg, client, publish1.json(), monkeypatch)

    activate1 = _propose(client, pg, v1, "activate", decisions=decisions)
    assert activate1.status_code == 202, activate1.content
    _approve_and_apply_future(pg, client, activate1.json(), monkeypatch)
    with tenant_context(ALPHA_ID, HQ_ID):
        assert WorkflowVersion.objects.get(id=v1["version_id"]).status == (
            WorkflowVersion.Status.ACTIVE
        )

    # Active versions cannot be retired through the Tier-1 retire endpoint.
    version = _call(
        client, pg["admin"], "GET", f"/api/v1/workflow-versions/{v1['version_id']}", org_id=HQ_ID
    ).json()
    retire_active = _call(
        client,
        pg["admin"],
        "POST",
        f"/api/v1/workflow-versions/{v1['version_id']}/retire",
        {"expected_version": version["version"], "reason": "Should be rejected."},
        org_id=HQ_ID,
    )
    assert retire_active.status_code == 409, retire_active.content

    # A second draft copies the active configuration and replaces v1 on activation.
    definition = _call(
        client, pg["admin"], "GET", f"/api/v1/workflows/{v1['definition_id']}", org_id=HQ_ID
    )
    assert definition.status_code == 200, definition.content
    created2 = _call(
        client,
        pg["admin"],
        "POST",
        f"/api/v1/workflows/{v1['definition_id']}/versions",
        {"expected_definition_version": definition.json()["version"]},
        org_id=HQ_ID,
    )
    assert created2.status_code == 201, created2.content
    v2_id = created2.json()["id"]
    assert created2.json()["configuration"] == _configuration()
    validated2 = _call(
        client,
        pg["admin"],
        "POST",
        f"/api/v1/workflow-versions/{v2_id}/validate",
        {"expected_version": created2.json()["version"]},
        org_id=HQ_ID,
    )
    assert validated2.status_code == 200, validated2.content
    v2 = {
        "code": v1["code"],
        "definition_id": v1["definition_id"],
        "version_id": v2_id,
        "validated": validated2.json(),
    }
    publish2 = _propose(client, pg, v2, "publish", decisions=decisions)
    assert publish2.status_code == 202, publish2.content
    _approve_and_apply_future(pg, client, publish2.json(), monkeypatch)
    activate2 = _propose(client, pg, v2, "activate", decisions=decisions)
    assert activate2.status_code == 202, activate2.content
    _approve_and_apply_future(pg, client, activate2.json(), monkeypatch)
    with tenant_context(ALPHA_ID, HQ_ID):
        assert WorkflowVersion.objects.get(id=v1["version_id"]).status == (
            WorkflowVersion.Status.RETIRED
        )
        assert WorkflowVersion.objects.get(id=v2_id).status == WorkflowVersion.Status.ACTIVE
        assert (
            WorkflowVersion.objects.filter(
                definition_id=v1["definition_id"],
                status=WorkflowVersion.Status.ACTIVE,
            ).count()
            == 1
        )
        assert OutboxEvent.objects.filter(
            tenant_id=ALPHA_ID,
            event_type="workflow.version.retired",
            aggregate_id=v1["version_id"],
        ).exists()

    # Blank withdrawal reasons are rejected before any state transition.
    version2 = _call(
        client, pg["admin"], "GET", f"/api/v1/workflow-versions/{v2_id}", org_id=HQ_ID
    ).json()
    for reason in ("", "   "):
        rejected = _call(
            client,
            pg["admin"],
            "POST",
            f"/api/v1/workflow-versions/{v2_id}/withdraw",
            {"expected_version": version2["version"], "reason": reason},
            org_id=HQ_ID,
        )
        assert rejected.status_code == 400, rejected.content
    withdrawn = _call(
        client,
        pg["admin"],
        "POST",
        f"/api/v1/workflow-versions/{v2_id}/withdraw",
        {"expected_version": version2["version"], "reason": "Withdraw after policy review."},
        org_id=HQ_ID,
    )
    assert withdrawn.status_code == 200, withdrawn.content
    with tenant_context(ALPHA_ID, HQ_ID):
        assert WorkflowVersion.objects.get(id=v2_id).status == WorkflowVersion.Status.RETIRED
        assert not WorkflowVersion.objects.filter(
            definition_id=v1["definition_id"], status=WorkflowVersion.Status.ACTIVE
        ).exists()
        assert AuditEvent.objects.filter(
            tenant_id=ALPHA_ID,
            action="workflow.version.retired",
            target_id=WorkflowVersion.objects.get(id=v2_id).id,
        ).exists()

    # Restoration creates a new draft from the last retained configuration.
    restored_def = _call(
        client, pg["admin"], "GET", f"/api/v1/workflows/{v1['definition_id']}", org_id=HQ_ID
    )
    restored = _call(
        client,
        pg["admin"],
        "POST",
        f"/api/v1/workflows/{v1['definition_id']}/versions",
        {"expected_definition_version": restored_def.json()["version"]},
        org_id=HQ_ID,
    )
    assert restored.status_code == 201, restored.content
    assert restored.json()["configuration"] == _configuration()
    assert restored.json()["status"] == WorkflowVersion.Status.DRAFT


def test_pg_governance_queue_filters_and_cross_tenant_read(pg, monkeypatch):
    client = Client()
    decisions = {"owner_group": {str(pg["checker"].id): "approve"}}
    created = _create_validated_version(client, pg)

    publish = _propose(client, pg, created, "publish", decisions=decisions)
    assert publish.status_code == 202, publish.content
    publish_change = publish.json()
    _approve_and_apply_future(pg, client, publish_change, monkeypatch)

    activate = _propose(client, pg, created, "activate", decisions=decisions)
    assert activate.status_code == 202, activate.content
    activate_change = activate.json()

    publish_only = _call(
        client,
        pg["admin"],
        "GET",
        "/api/v1/authorization/governance-changes?change_type=workflow_publish",
        org_id=HQ_ID,
    )
    assert publish_only.status_code == 200, publish_only.content
    publish_rows = publish_only.json()["results"]
    publish_ids = {row["id"] for row in publish_rows}
    assert publish_change["id"] in publish_ids
    assert activate_change["id"] not in publish_ids
    assert {row["change_type"] for row in publish_rows} == {"workflow_publish"}

    both = _call(
        client,
        pg["admin"],
        "GET",
        "/api/v1/authorization/governance-changes"
        "?change_type=workflow_publish&change_type=workflow_activate",
        org_id=HQ_ID,
    )
    assert both.status_code == 200, both.content
    both_ids = {row["id"] for row in both.json()["results"]}
    assert {publish_change["id"], activate_change["id"]} <= both_ids
    assert {row["change_type"] for row in both.json()["results"]} <= {
        "workflow_publish",
        "workflow_activate",
    }

    by_org = _call(
        client,
        pg["admin"],
        "GET",
        f"/api/v1/authorization/governance-changes?organization_id={HQ_ID}",
        org_id=HQ_ID,
    )
    assert by_org.status_code == 200, by_org.content
    assert {publish_change["id"], activate_change["id"]} <= {
        row["id"] for row in by_org.json()["results"]
    }

    other_org = _call(
        client,
        pg["admin"],
        "GET",
        f"/api/v1/authorization/governance-changes?organization_id={LAB_ID}",
        org_id=HQ_ID,
    )
    assert other_org.status_code == 200, other_org.content
    assert publish_change["id"] not in {row["id"] for row in other_org.json()["results"]}
    assert activate_change["id"] not in {row["id"] for row in other_org.json()["results"]}

    bad_org = _call(
        client,
        pg["admin"],
        "GET",
        "/api/v1/authorization/governance-changes?organization_id=not-a-uuid",
        org_id=HQ_ID,
    )
    assert bad_org.status_code == 400, bad_org.content
    assert bad_org.json()["error"]["code"] == "validation_error"

    bad_type = _call(
        client,
        pg["admin"],
        "GET",
        "/api/v1/authorization/governance-changes?change_type=not_a_type",
        org_id=HQ_ID,
    )
    assert bad_type.status_code == 400, bad_type.content
    assert bad_type.json()["error"]["code"] == "validation_error"

    beta_queue = _call(
        client,
        pg["beta_admin"],
        "GET",
        "/api/v1/authorization/governance-changes",
        org_id=BETA_HQ_ID,
    )
    assert beta_queue.status_code == 200, beta_queue.content
    beta_ids = {row["id"] for row in beta_queue.json()["results"]}
    assert publish_change["id"] not in beta_ids
    assert activate_change["id"] not in beta_ids
