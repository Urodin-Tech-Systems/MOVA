"""D4.1 workflow persistence and lifecycle foundation tests.

These tests run on the default test database (SQLite in memory). They verify
model behaviour, database constraints visible there, lifecycle guards and
permission registration. PostgreSQL FORCE RLS, trigger and concurrency evidence
lives in tests/security/test_d4_1_workflow_rls.py and is never inferred from
this module.
"""
from __future__ import annotations

import copy
import importlib
from datetime import timedelta

import pytest
from django.apps import apps as django_apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from platform_core.authorization.bootstrap import (
    ensure_permission_catalogue,
    ensure_system_roles,
)
from platform_core.authorization.models import Permission, Role, RolePermission
from platform_core.authorization.registry import PERMISSIONS
from platform_core.identity.models import User
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion


@pytest.fixture()
def wf_data(db):
    tenant = Tenant.objects.create(name="D4 Tenant", slug="d4-tenant")
    org = Organization.objects.create(tenant=tenant, name="D4 Org", code="D4ORG")
    org2 = Organization.objects.create(tenant=tenant, name="D4 Other", code="D4OTHER")
    other_tenant = Tenant.objects.create(name="Other Tenant", slug="other-tenant")
    other_org = Organization.objects.create(
        tenant=other_tenant, name="Other Org", code="OTHERORG"
    )
    actor = User.objects.create_user(email="d4-actor@mova.local", password="test-pass")
    return {
        "tenant": tenant,
        "org": org,
        "org2": org2,
        "other_tenant": other_tenant,
        "other_org": other_org,
        "actor": actor,
    }


def make_definition(data, code="REQ_APPROVAL", organization=None, **kwargs):
    organization = organization or data["org"]
    return WorkflowDefinition.objects.create(
        tenant=organization.tenant,
        organization=organization,
        code=code,
        domain=kwargs.pop("domain", "procurement"),
        transaction_type=kwargs.pop("transaction_type", "requisition"),
        name=kwargs.pop("name", "Requisition approval"),
        description=kwargs.pop("description", "Default requisition approval route"),
        **kwargs,
    )


VALID_DRAFT_CONFIGURATION = {
    "schema_version": 1,
    "stages": [
        {
            "id": "approval",
            "name": "Approval",
            "approval_groups": [
                {
                    "id": "line_manager",
                    "resolver": {"type": "requester_manager"},
                    "quorum": {"type": "any"},
                }
            ],
            "on_reject": "reject",
        }
    ],
}


def make_draft(definition, sequence=1, configuration=None):
    return WorkflowVersion.objects.create(
        tenant=definition.tenant,
        organization=definition.organization,
        definition=definition,
        sequence=sequence,
        configuration=(
            copy.deepcopy(VALID_DRAFT_CONFIGURATION)
            if configuration is None
            else configuration
        ),
    )


def validate_version(version):
    version.status = WorkflowVersion.Status.VALIDATED
    version.save()
    return version


def publish_version(version, actor=None):
    if version.status == WorkflowVersion.Status.DRAFT:
        validate_version(version)
    version.status = WorkflowVersion.Status.PUBLISHED
    version.published_at = timezone.now()
    version.published_by = actor
    version.save()
    return version


def activate_version(version, actor=None):
    version.status = WorkflowVersion.Status.ACTIVE
    version.activated_at = timezone.now()
    version.activated_by = actor
    version.save()
    return version


def retire_version(version, actor=None):
    version.status = WorkflowVersion.Status.RETIRED
    version.retired_at = timezone.now()
    version.retired_by = actor
    version.save()
    return version


# --- Model and ownership behaviour -------------------------------------------


@pytest.mark.django_db
def test_definition_persists_matcher_display_and_concurrency_fields(wf_data):
    definition = make_definition(wf_data)
    definition.refresh_from_db()
    assert definition.tenant_id == wf_data["tenant"].id
    assert definition.organization_id == wf_data["org"].id
    assert definition.code == "REQ_APPROVAL"
    assert definition.domain == "procurement"
    assert definition.transaction_type == "requisition"
    assert definition.name == "Requisition approval"
    assert definition.description == "Default requisition approval route"
    assert definition.status == WorkflowDefinition.Status.ACTIVE
    assert definition.version == 1
    assert definition.created_at is not None and definition.updated_at is not None
    assert str(definition) == "REQ_APPROVAL (procurement/requisition)"


@pytest.mark.django_db
def test_definition_code_is_unique_per_organization(wf_data):
    make_definition(wf_data, code="DUP_CODE")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_definition(wf_data, code="DUP_CODE")
    # Another organization may use the same stable definition code.
    sibling = make_definition(wf_data, code="DUP_CODE", organization=wf_data["org2"])
    assert sibling.organization_id == wf_data["org2"].id


@pytest.mark.django_db
def test_definition_clean_rejects_cross_tenant_organization_and_invalid_codes(wf_data):
    bad = WorkflowDefinition(
        tenant=wf_data["tenant"],
        organization=wf_data["other_org"],
        code="VALID_CODE",
        domain="procurement",
        transaction_type="requisition",
        name="Bad tenant",
    )
    with pytest.raises(ValidationError) as exc:
        bad.full_clean()
    assert "organization" in exc.value.message_dict

    bad_code = WorkflowDefinition(
        tenant=wf_data["tenant"],
        organization=wf_data["org"],
        code="has space",
        domain="procurement",
        transaction_type="requisition",
        name="Bad code",
    )
    with pytest.raises(ValidationError) as exc:
        bad_code.full_clean()
    assert "code" in exc.value.message_dict


@pytest.mark.django_db
def test_definition_tenant_and_organization_ownership_is_immutable(wf_data):
    definition = make_definition(wf_data)
    definition.organization = wf_data["org2"]
    with pytest.raises(ValidationError, match="ownership is immutable"):
        definition.save()
    definition.organization_id = wf_data["org"].id
    definition.tenant = wf_data["other_tenant"]
    with pytest.raises(ValidationError, match="ownership is immutable"):
        definition.save()
    stored = WorkflowDefinition.objects.get(pk=definition.pk)
    assert stored.tenant_id == wf_data["tenant"].id
    assert stored.organization_id == wf_data["org"].id


# --- Version sequencing and active uniqueness -------------------------------


@pytest.mark.django_db
def test_version_sequence_and_ownership_are_validated(wf_data):
    definition = make_definition(wf_data)
    v1 = make_draft(definition, sequence=1)
    assert v1.status == WorkflowVersion.Status.DRAFT
    assert v1.version == 1
    with pytest.raises(IntegrityError), transaction.atomic():
        make_draft(definition, sequence=1)
    make_draft(definition, sequence=2)
    other_definition = make_definition(wf_data, code="OTHER_ROUTE")
    assert make_draft(other_definition, sequence=1).sequence == 1

    wrong_org = WorkflowVersion(
        tenant=wf_data["tenant"],
        organization=wf_data["org2"],
        definition=definition,
        sequence=3,
        configuration={},
    )
    with pytest.raises(ValidationError) as exc:
        wrong_org.full_clean()
    assert "definition" in exc.value.message_dict

    non_object = make_draft(definition, sequence=3, configuration=["not", "an", "object"])
    with pytest.raises(ValidationError) as exc:
        non_object.full_clean()
    assert "configuration" in exc.value.message_dict


@pytest.mark.django_db
def test_version_tenant_organization_and_definition_ownership_are_immutable(wf_data):
    definition = make_definition(wf_data)
    other_definition = make_definition(wf_data, code="OTHER_ROUTE")
    version = make_draft(definition)

    for field, value in (
        ("definition", other_definition),
        ("organization", wf_data["org2"]),
        ("tenant", wf_data["other_tenant"]),
    ):
        original = getattr(version, field)
        setattr(version, field, value)
        with pytest.raises(ValidationError, match="ownership is immutable"):
            version.save()
        setattr(version, field, original)
    stored = WorkflowVersion.objects.get(pk=version.pk)
    assert stored.definition_id == definition.id
    assert stored.organization_id == wf_data["org"].id
    assert stored.tenant_id == wf_data["tenant"].id


@pytest.mark.django_db
def test_exactly_one_active_version_per_definition_at_database_level(wf_data):
    definition = make_definition(wf_data)
    v1 = publish_version(make_draft(definition, sequence=1), wf_data["actor"])
    v2 = publish_version(make_draft(definition, sequence=2), wf_data["actor"])
    activate_version(v1, wf_data["actor"])
    with pytest.raises(IntegrityError), transaction.atomic():
        activate_version(v2, wf_data["actor"])
    assert (
        WorkflowVersion.objects.filter(
            definition=definition, status=WorkflowVersion.Status.ACTIVE
        ).count()
        == 1
    )
    # A different definition has its own single-active slot.
    other_definition = make_definition(wf_data, code="OTHER_ROUTE")
    other_version = publish_version(
        make_draft(other_definition, sequence=1), wf_data["actor"]
    )
    activate_version(other_version, wf_data["actor"])
    assert WorkflowVersion.objects.filter(
        status=WorkflowVersion.Status.ACTIVE
    ).count() == 2


# --- Lifecycle and metadata constraints -------------------------------------


@pytest.mark.django_db
def test_definition_status_choices_enforced_by_database(wf_data):
    definition = make_definition(wf_data)
    with pytest.raises(IntegrityError), transaction.atomic():
        WorkflowDefinition.objects.filter(pk=definition.pk).update(status="invalid")


@pytest.mark.django_db
def test_lifecycle_metadata_constraints_enforced_by_database(wf_data):
    definition = make_definition(wf_data)
    version = validate_version(make_draft(definition))
    # Published requires a publication timestamp.
    version.status = WorkflowVersion.Status.PUBLISHED
    with pytest.raises(IntegrityError), transaction.atomic():
        version.save()
    version.refresh_from_db()
    assert version.status == WorkflowVersion.Status.VALIDATED

    # Actor evidence requires the matching timestamp.
    version.status = WorkflowVersion.Status.PUBLISHED
    version.published_at = timezone.now()
    version.published_by = wf_data["actor"]
    version.save()
    draft = make_draft(definition, sequence=2)
    draft.published_by = wf_data["actor"]
    with pytest.raises(IntegrityError), transaction.atomic():
        draft.save()

    # Active requires activation evidence and cannot be active while published.
    active = make_draft(definition, sequence=3)
    validate_version(active)
    active.status = WorkflowVersion.Status.PUBLISHED
    active.published_at = timezone.now()
    active.activated_at = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        active.save()


@pytest.mark.django_db
def test_invalid_lifecycle_transitions_are_rejected_by_model(wf_data):
    definition = make_definition(wf_data)
    draft = make_draft(definition)
    draft.status = WorkflowVersion.Status.PUBLISHED
    draft.published_at = timezone.now()
    with pytest.raises(ValidationError, match="Invalid workflow version lifecycle transition"):
        draft.save()
    draft.refresh_from_db()
    validate_version(draft)
    publish_version(draft, wf_data["actor"])
    draft.status = WorkflowVersion.Status.VALIDATED
    with pytest.raises(ValidationError, match="Invalid workflow version lifecycle transition"):
        draft.save()


@pytest.mark.django_db
def test_published_version_content_and_publication_evidence_is_immutable(wf_data):
    definition = make_definition(wf_data)
    version = publish_version(make_draft(definition), wf_data["actor"])
    original_published_at = version.published_at

    version.configuration = {"schema_version": 1, "stages": [{"code": "changed"}]}
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    version.sequence = 99
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    version.published_at = original_published_at + timedelta(seconds=1)
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    version.published_by = None
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    with pytest.raises(ValidationError, match="cannot be deleted"):
        version.delete()
    assert WorkflowVersion.objects.filter(pk=version.pk).exists()


@pytest.mark.django_db
def test_activation_and_retirement_evidence_can_only_advance_once(wf_data):
    definition = make_definition(wf_data)
    version = publish_version(make_draft(definition), wf_data["actor"])

    # Activation evidence may only be set by published -> active.
    version.activated_at = timezone.now()
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()

    activate_version(version, wf_data["actor"])
    original_activated_at = version.activated_at
    version.activated_at = original_activated_at + timedelta(seconds=1)
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    version.activated_by = None
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()

    retire_version(version, wf_data["actor"])
    original_retired_at = version.retired_at
    version.retired_at = original_retired_at + timedelta(seconds=1)
    with pytest.raises(ValidationError, match="Retired workflow versions"):
        version.save()


@pytest.mark.django_db
def test_retired_version_cannot_be_reactivated(wf_data):
    definition = make_definition(wf_data)
    version = publish_version(make_draft(definition), wf_data["actor"])
    activate_version(version, wf_data["actor"])
    retire_version(version, wf_data["actor"])
    version.refresh_from_db()
    for target in (WorkflowVersion.Status.ACTIVE, WorkflowVersion.Status.PUBLISHED):
        version.status = target
        with pytest.raises(ValidationError, match="terminal|cannot be reactivated"):
            version.save()
        version.refresh_from_db()
    version.configuration = {"schema_version": 1, "stages": [{"code": "changed"}]}
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    with pytest.raises(ValidationError, match="cannot be deleted"):
        version.delete()


@pytest.mark.django_db
def test_draft_retirement_is_terminal_and_has_no_publication_metadata(wf_data):
    definition = make_definition(wf_data)
    draft = make_draft(definition)
    retire_version(draft, wf_data["actor"])
    draft.refresh_from_db()
    assert draft.status == WorkflowVersion.Status.RETIRED
    assert draft.published_at is None and draft.activated_at is None
    draft.status = WorkflowVersion.Status.VALIDATED
    with pytest.raises(ValidationError, match="terminal|cannot be reactivated"):
        draft.save()


# --- Permissions and migration seeding --------------------------------------


@pytest.mark.django_db
def test_only_two_workflow_permissions_registered_and_seeded(wf_data):
    workflow_codes = {code for code in PERMISSIONS if code.startswith("workflow.")}
    assert workflow_codes == {"workflow.definition.read", "workflow.definition.manage"}
    read = PERMISSIONS["workflow.definition.read"]
    manage = PERMISSIONS["workflow.definition.manage"]
    assert read.module == manage.module == "workflow"
    assert read.requires_organization is True and manage.requires_organization is True
    assert read.is_sensitive is False and read.inheritance == "read"
    assert manage.is_sensitive is True and manage.inheritance == "none"

    ensure_permission_catalogue()
    for code, sensitive, inheritance in (
        ("workflow.definition.read", False, "read"),
        ("workflow.definition.manage", True, "none"),
    ):
        row = Permission.objects.get(code=code)
        assert row.module == "workflow"
        assert row.is_sensitive is sensitive
        assert row.inheritance == inheritance

    roles = ensure_system_roles(wf_data["tenant"])
    assert RolePermission.objects.filter(
        role=roles["owner"], permission__code="workflow.definition.read"
    ).exists()
    assert RolePermission.objects.filter(
        role=roles["owner"], permission__code="workflow.definition.manage"
    ).exists()
    assert RolePermission.objects.filter(
        role=roles["admin"], permission__code="workflow.definition.manage"
    ).exists()
    assert RolePermission.objects.filter(
        role=roles["member"], permission__code="workflow.definition.read"
    ).exists()
    assert not RolePermission.objects.filter(
        role=roles["member"], permission__code="workflow.definition.manage"
    ).exists()


@pytest.mark.django_db
def test_permission_seed_migration_is_idempotent_and_owner_admin_only(wf_data):
    ensure_permission_catalogue()
    ensure_system_roles(wf_data["tenant"])
    custom = Role.objects.create(
        tenant=wf_data["tenant"], code="custom_workflow", name="Custom workflow"
    )
    RolePermission.objects.filter(permission__code__startswith="workflow.").delete()

    mod = importlib.import_module(
        "platform_core.authorization.migrations.0018_seed_workflow_definition_permissions"
    )

    class FakeEditor:
        connection = type("Connection", (), {"alias": "default", "vendor": "sqlite"})()

    for _ in range(2):
        mod.seed_permissions(django_apps, FakeEditor())
    for code in ("workflow.definition.read", "workflow.definition.manage"):
        assert Permission.objects.filter(code=code).count() == 1
        assert RolePermission.objects.filter(
            permission__code=code, role__code="owner", role__is_system=True
        ).count() == 1
        assert RolePermission.objects.filter(
            permission__code=code, role__code="admin", role__is_system=True
        ).count() == 1
        assert not RolePermission.objects.filter(role=custom, permission__code=code).exists()


@pytest.mark.django_db
def test_definition_save_rejects_organization_from_another_tenant(wf_data):
    invalid = WorkflowDefinition(
        tenant=wf_data["tenant"],
        organization=wf_data["other_org"],
        code="CROSS_TENANT_ORG",
        domain="procurement",
        transaction_type="requisition",
        name="Invalid ownership",
    )
    with pytest.raises(ValidationError, match="belong to the definition tenant"):
        invalid.save()


@pytest.mark.django_db
def test_version_save_rejects_parent_ownership_mismatch(wf_data):
    definition = make_definition(wf_data)
    invalid = WorkflowVersion(
        tenant=wf_data["other_tenant"],
        organization=wf_data["other_org"],
        definition=definition,
        sequence=90,
        configuration=VALID_DRAFT_CONFIGURATION,
    )
    with pytest.raises(ValidationError):
        invalid.save()
    assert not WorkflowVersion.objects.filter(sequence=90).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status,evidence",
    [
        ("validated", {}),
        ("published", {"published_at": timezone.now()}),
        ("active", {"published_at": timezone.now(), "activated_at": timezone.now()}),
        ("retired", {"retired_at": timezone.now()}),
    ],
)
def test_version_creation_must_start_as_draft(wf_data, status, evidence):
    definition = make_definition(wf_data)
    invalid = WorkflowVersion(
        tenant=definition.tenant,
        organization=definition.organization,
        definition=definition,
        sequence=91,
        configuration=VALID_DRAFT_CONFIGURATION,
        status=status,
        **evidence,
    )
    with pytest.raises(ValidationError, match="created as drafts"):
        invalid.save()
    assert not WorkflowVersion.objects.filter(definition=definition, sequence=91).exists()


@pytest.mark.django_db
def test_configuration_update_fields_also_persists_derived_schema_version(wf_data):
    definition = make_definition(wf_data)
    version = make_draft(definition, sequence=92)
    version.configuration = {"schema_version": 2, "stages": []}
    version.save(update_fields=["configuration"])
    version.refresh_from_db()
    assert version.configuration["schema_version"] == 2
    assert version.schema_version == 2
