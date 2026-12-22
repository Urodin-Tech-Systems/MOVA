"""D4.2 typed workflow schema and validation tests.

Pure validator tests are database-free. Persisted schema-version and lifecycle
tests use SQLite as functional evidence only; PostgreSQL FORCE RLS/constraint
evidence lives in tests/security/test_d4_2_workflow_schema_constraints.py.
"""
from __future__ import annotations

import copy

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from platform_core.identity.models import User
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion
from platform_core.workflow.validation import validate_configuration


def minimal_configuration():
    return {
        "schema_version": 1,
        "stages": [
            {
                "id": "approval",
                "name": "Approval",
                "approval_groups": [
                    {
                        "id": "manager_group",
                        "resolver": {"type": "requester_manager"},
                        "quorum": {"type": "any"},
                    }
                ],
                "on_reject": "reject",
            }
        ],
    }


def parallel_configuration(group_quorum=None):
    config = minimal_configuration()
    stage = config["stages"][0]
    stage["approval_groups"] = [
        {
            "id": "finance",
            "resolver": {"type": "role_holder", "role_code": "finance.approver"},
            "quorum": {"type": "any"},
        },
        {
            "id": "operations",
            "resolver": {"type": "functional_lead"},
            "quorum": {"type": "all"},
        },
    ]
    if group_quorum is not None:
        stage["group_quorum"] = group_quorum
    return config


def stage(identifier="stage_one", on_reject="reject"):
    return {
        "id": identifier,
        "name": identifier.replace("_", " ").title(),
        "approval_groups": [
            {
                "id": f"{identifier}_group",
                "resolver": {"type": "requester_manager"},
                "quorum": {"type": "any"},
            }
        ],
        "on_reject": on_reject,
    }


def issue_pairs(result):
    return [(issue.code, issue.path) for issue in result.issues]


def assert_issue(result, code, path=None):
    pairs = issue_pairs(result)
    if path is None:
        assert any(issue_code == code for issue_code, _ in pairs), pairs
    else:
        assert (code, path) in pairs, pairs


# --- Valid configurations ---------------------------------------------------


def test_valid_minimal_configuration_contract_and_no_mutation():
    config = minimal_configuration()
    original = copy.deepcopy(config)
    result = validate_configuration(config)

    assert result.valid is True
    assert result.schema_version == 1
    assert result.issues == ()
    assert result.errors == ()
    assert result.error_codes == ()
    assert result.as_dict() == {
        "valid": True,
        "schema_version": 1,
        "issues": [],
    }
    assert config == original


def test_valid_sequential_stages_and_explicit_references():
    config = minimal_configuration()
    first = stage("first")
    second = stage("second", on_reject="return_for_correction")
    second["return_to_stage_id"] = "first"
    second["resubmission"] = {"max_attempts": 3, "require_comment": True}
    second["sla"] = {
        "approval_timeout_minutes": 120,
        "reminder_after_minutes": 30,
        "escalation_after_minutes": 121,
    }
    second["policy"] = {"allow_reassign": False, "allow_delegate": True}
    third = stage("third")
    third["condition"] = {
        "all": [
            {"operand": "transaction.amount", "operator": "gte", "value": 1000},
            {
                "any": [
                    {
                        "operand": "transaction.category",
                        "operator": "in",
                        "value": ["IT_EQUIPMENT", "SERVICES:CLOUD"],
                    },
                    {
                        "operand": "transaction.project",
                        "operator": "eq",
                        "value": "PROJECT-ALPHA",
                    },
                ]
            },
        ]
    }
    config["stages"] = [first, second, third]
    config["stages"][2]["group_quorum"] = {"type": "all"}
    config["stages"][2]["approval_groups"][0]["condition"] = {
        "operand": "transaction.site",
        "operator": "neq",
        "value": "SITE_MAIN",
    }
    config["stages"][2]["approval_groups"][0]["name"] = "Stage manager"

    result = validate_configuration(config)
    assert result.valid, issue_pairs(result)


def test_valid_parallel_groups_require_explicit_group_quorum():
    for quorum in (
        {"type": "any"},
        {"type": "all"},
        {"type": "count", "count": 1},
        {"type": "count", "count": 2},
        {"type": "percentage", "percentage": 1},
        {"type": "percentage", "percentage": 100},
    ):
        result = validate_configuration(parallel_configuration(quorum))
        assert result.valid, (quorum, issue_pairs(result))

    missing = validate_configuration(parallel_configuration())
    assert not missing.valid
    assert_issue(missing, "field.required", "stages[0].group_quorum")

    too_many = validate_configuration(
        parallel_configuration({"type": "count", "count": 3})
    )
    assert_issue(
        too_many, "quorum.exceeds_group_count", "stages[0].group_quorum.count"
    )


def test_quorum_boundaries_and_contradictions():
    valid_cases = [
        {"type": "any"},
        {"type": "all"},
        {"type": "count", "count": 1},
        {"type": "percentage", "percentage": 1},
        {"type": "percentage", "percentage": 100},
    ]
    for quorum in valid_cases:
        config = minimal_configuration()
        config["stages"][0]["group_quorum"] = quorum
        assert validate_configuration(config).valid, quorum

    invalid_cases = [
        ({"type": "count", "count": 0}, "quorum.out_of_range", "count"),
        ({"type": "count", "count": 101}, "quorum.out_of_range", "count"),
        ({"type": "count"}, "field.required", "count"),
        ({"type": "count", "count": True}, "field.type", "count"),
        ({"type": "percentage", "percentage": 0}, "quorum.out_of_range", "percentage"),
        ({"type": "percentage", "percentage": 101}, "quorum.out_of_range", "percentage"),
        ({"type": "percentage"}, "field.required", "percentage"),
        (
            {"type": "any", "count": 1},
            "quorum.contradictory",
            "count",
        ),
        (
            {"type": "all", "percentage": 50},
            "quorum.contradictory",
            "percentage",
        ),
        (
            {"type": "count", "count": 1, "percentage": 50},
            "quorum.contradictory",
            "percentage",
        ),
        (
            {"type": "percentage", "percentage": 50, "count": 1},
            "quorum.contradictory",
            "count",
        ),
        ({"type": "majority"}, "quorum.type.unsupported", "type"),
    ]
    for quorum, code, suffix in invalid_cases:
        config = minimal_configuration()
        config["stages"][0]["group_quorum"] = quorum
        result = validate_configuration(config)
        assert_issue(result, code, f"stages[0].group_quorum.{suffix}")

    non_object = minimal_configuration()
    non_object["stages"][0]["group_quorum"] = []
    assert_issue(
        validate_configuration(non_object),
        "field.type",
        "stages[0].group_quorum",
    )


def test_single_approver_resolver_capacity_limits_count_quorum():
    config = minimal_configuration()
    group = config["stages"][0]["approval_groups"][0]
    group["resolver"] = {"type": "unit_manager", "ancestor_fallback": True}
    group["quorum"] = {"type": "count", "count": 2}
    result = validate_configuration(config)
    assert_issue(
        result,
        "quorum.exceeds_resolver_capacity",
        "stages[0].approval_groups[0].quorum.count",
    )
    group["quorum"] = {"type": "count", "count": 1}
    assert validate_configuration(config).valid


def test_all_supported_resolvers_and_deferred_or_unsupported_rejections():
    resolvers = [
        {"type": "unit_manager"},
        {"type": "unit_manager", "ancestor_fallback": True},
        {"type": "unit_manager", "ancestor_fallback": False},
        {"type": "requester_manager"},
        {"type": "role_holder", "role_code": "finance.approver"},
        {"type": "role_holder", "role_code": "ops:lead"},
        {"type": "functional_lead"},
    ]
    for resolver in resolvers:
        config = minimal_configuration()
        config["stages"][0]["approval_groups"][0]["resolver"] = resolver
        result = validate_configuration(config)
        assert result.valid, (resolver, issue_pairs(result))

    resolver_path = "stages[0].approval_groups[0].resolver"
    invalid_cases = [
        (
            {"type": "unit_manager", "ancestor_fallback": "yes"},
            "field.type",
            f"{resolver_path}.ancestor_fallback",
        ),
        (
            {"type": "requester_manager", "ancestor_fallback": True},
            "field.unknown",
            f"{resolver_path}.ancestor_fallback",
        ),
        (
            {"type": "role_holder"},
            "field.required",
            f"{resolver_path}.role_code",
        ),
        (
            {"type": "role_holder", "role_code": "has space"},
            "field.invalid",
            f"{resolver_path}.role_code",
        ),
        (
            {"type": "role_holder", "role_code": 12},
            "field.type",
            f"{resolver_path}.role_code",
        ),
        (
            {"type": "requester_manager", "user_id": "not-allowed"},
            "field.unknown",
            f"{resolver_path}.user_id",
        ),
        (
            {"type": "authority_holder"},
            "resolver.deferred",
            f"{resolver_path}.type",
        ),
        (
            {"type": "budget_holder"},
            "resolver.deferred",
            f"{resolver_path}.type",
        ),
        (
            {"type": "dynamic_expression"},
            "resolver.unsupported",
            f"{resolver_path}.type",
        ),
        ({"type": 1}, "field.type", f"{resolver_path}.type"),
        ({}, "field.required", f"{resolver_path}.type"),
    ]
    for resolver, code, path in invalid_cases:
        config = minimal_configuration()
        config["stages"][0]["approval_groups"][0]["resolver"] = resolver
        assert_issue(validate_configuration(config), code, path)

    non_object = minimal_configuration()
    non_object["stages"][0]["approval_groups"][0]["resolver"] = "unit_manager"
    assert_issue(validate_configuration(non_object), "field.type", resolver_path)


# --- Typed condition guards -------------------------------------------------


def test_typed_guard_operands_and_operators():
    numeric_config = minimal_configuration()
    numeric_config["stages"][0]["condition"] = {
        "operand": "transaction.amount",
        "operator": "gte",
        "value": 0,
    }
    for operator in ("eq", "neq", "lt", "lte", "gt", "gte"):
        numeric_config["stages"][0]["condition"] = {
            "operand": "transaction.amount",
            "operator": operator,
            "value": 12.5,
        }
        result = validate_configuration(numeric_config)
        assert result.valid, (operator, issue_pairs(result))

    for operand in (
        "transaction.category",
        "transaction.project",
        "transaction.site",
        "transaction.department",
        "transaction.cost_centre",
    ):
        for operator, value in (
            ("eq", "CODE_A"),
            ("neq", "CODE_B"),
            ("in", ["CODE_A", "CODE_B"]),
            ("not_in", ["CODE_A:PARENT"]),
        ):
            config = minimal_configuration()
            config["stages"][0]["approval_groups"][0]["condition"] = {
                "operand": operand,
                "operator": operator,
                "value": value,
            }
            result = validate_configuration(config)
            assert result.valid, (operand, operator, issue_pairs(result))


def test_guard_invalid_types_operands_values_and_structure():
    condition_path = "stages[0].condition"

    def with_condition(condition):
        config = minimal_configuration()
        config["stages"][0]["condition"] = condition
        return validate_configuration(config)

    assert_issue(
        with_condition(
            {"operand": "transaction.amount", "operator": "in", "value": [1]}
        ),
        "guard.operator.incompatible",
        f"{condition_path}.operator",
    )
    assert_issue(
        with_condition(
            {"operand": "transaction.category", "operator": "gt", "value": "A"}
        ),
        "guard.operator.incompatible",
        f"{condition_path}.operator",
    )
    assert_issue(
        with_condition(
            {"operand": "transaction.category", "operator": "like", "value": "A"}
        ),
        "guard.operator.unsupported",
        f"{condition_path}.operator",
    )
    assert_issue(
        with_condition(
            {"operand": "user.id", "operator": "eq", "value": "U1"}
        ),
        "guard.operand.unsupported",
        f"{condition_path}.operand",
    )
    assert_issue(
        with_condition(
            {"operand": "eval('1+1')", "operator": "eq", "value": 2}
        ),
        "guard.operand.unsupported",
        f"{condition_path}.operand",
    )
    assert_issue(
        with_condition(
            {
                "operand": "transaction.amount",
                "operator": "gte",
                "value": 10,
                "expression": "amount > 10",
            }
        ),
        "field.unknown",
        f"{condition_path}.expression",
    )
    assert_issue(
        with_condition({"operator": "eq", "value": "A"}),
        "field.required",
        f"{condition_path}.operand",
    )
    assert_issue(
        with_condition({"operand": "transaction.category", "value": "A"}),
        "field.required",
        f"{condition_path}.operator",
    )
    assert_issue(
        with_condition({"operand": "transaction.category", "operator": "eq"}),
        "field.required",
        f"{condition_path}.value",
    )
    assert_issue(with_condition({}), "guard.empty", condition_path)
    assert_issue(with_condition([]), "guard.type", condition_path)
    assert_issue(
        with_condition({"all": [], "any": []}),
        "guard.shape",
        condition_path,
    )
    assert_issue(
        with_condition(
            {
                "operand": "transaction.category",
                "operator": "eq",
                "value": "A",
                "all": [],
            }
        ),
        "guard.shape",
        condition_path,
    )
    assert_issue(
        with_condition({"all": {}}),
        "field.type",
        f"{condition_path}.all",
    )
    assert_issue(
        with_condition({"all": []}),
        "guard.empty",
        f"{condition_path}.all",
    )
    assert_issue(
        with_condition(
            {"all": [{"operand": "transaction.category", "operator": "eq", "value": "A"}] * 17}
        ),
        "guard.too_many",
        f"{condition_path}.all",
    )

    leaf = {"operand": "transaction.category", "operator": "eq", "value": "A"}
    nested = leaf
    for _ in range(4):
        nested = {"all": [nested]}
    assert_issue(with_condition(nested), "guard.too_deep")

    many_nodes = {
        "all": [
            {
                "all": [
                    {"operand": "transaction.category", "operator": "eq", "value": "A"},
                    {"operand": "transaction.category", "operator": "eq", "value": "B"},
                ]
            }
            for _ in range(11)
        ]
    }
    assert_issue(with_condition(many_nodes), "guard.too_complex")

    value_cases = [
        (
            {"operand": "transaction.amount", "operator": "eq", "value": "10"},
            "guard.value.type",
            f"{condition_path}.value",
        ),
        (
            {"operand": "transaction.amount", "operator": "eq", "value": True},
            "guard.value.type",
            f"{condition_path}.value",
        ),
        (
            {"operand": "transaction.category", "operator": "eq", "value": ["A"]},
            "guard.value.type",
            f"{condition_path}.value",
        ),
        (
            {"operand": "transaction.category", "operator": "eq", "value": "bad code"},
            "guard.value.invalid",
            f"{condition_path}.value",
        ),
        (
            {"operand": "transaction.category", "operator": "in", "value": "A"},
            "guard.value.type",
            f"{condition_path}.value",
        ),
        (
            {"operand": "transaction.category", "operator": "in", "value": []},
            "guard.value.empty",
            f"{condition_path}.value",
        ),
        (
            {"operand": "transaction.category", "operator": "in", "value": ["A"] * 51},
            "guard.value.too_many",
            f"{condition_path}.value",
        ),
        (
            {"operand": "transaction.category", "operator": "in", "value": ["A", "A"]},
            "guard.value.duplicate",
            f"{condition_path}.value[1]",
        ),
        (
            {"operand": "transaction.category", "operator": "in", "value": ["A", 2]},
            "guard.value.type",
            f"{condition_path}.value[1]",
        ),
    ]
    for condition, code, path in value_cases:
        assert_issue(with_condition(condition), code, path)


# --- Strict document, field, identifier and relationship rules -------------


def test_document_types_versions_and_size_limits():
    assert_issue(validate_configuration([]), "document.type", "$")
    assert_issue(validate_configuration("{}"), "document.type", "$")

    missing_version = minimal_configuration()
    del missing_version["schema_version"]
    result = validate_configuration(missing_version)
    assert_issue(result, "field.required", "schema_version")
    assert result.schema_version is None

    for bad_version in (2, 0, -1):
        config = minimal_configuration()
        config["schema_version"] = bad_version
        result = validate_configuration(config)
        assert_issue(result, "schema_version.unsupported", "schema_version")
        assert result.schema_version == bad_version

    for bad_type in (True, "1", 1.0, None):
        config = minimal_configuration()
        config["schema_version"] = bad_type
        result = validate_configuration(config)
        assert_issue(result, "field.type", "schema_version")
        assert result.schema_version is None

    missing_stages = minimal_configuration()
    del missing_stages["stages"]
    assert_issue(validate_configuration(missing_stages), "field.required", "stages")

    non_list = minimal_configuration()
    non_list["stages"] = {}
    assert_issue(validate_configuration(non_list), "field.type", "stages")

    empty = minimal_configuration()
    empty["stages"] = []
    assert_issue(validate_configuration(empty), "stages.empty", "stages")

    too_many = minimal_configuration()
    too_many["stages"] = [
        stage(f"stage_{index}") for index in range(51)
    ]
    assert_issue(validate_configuration(too_many), "stages.too_many", "stages")

    for code, config, path in (
        ("config.not_serializable", {"value": object()}, "$"),
        ("config.not_serializable", {"value": float("nan")}, "$"),
        ("config.too_large", {"blob": "a" * 70000}, "$"),
        ("config.too_complex", {"items": [0] * 2001}, "$"),
    ):
        assert_issue(validate_configuration(config), code, path)

    nested = {}
    for _ in range(18):
        nested = {"a": nested}
    assert_issue(validate_configuration({"nested": nested}), "config.too_deep")

    assert_issue(validate_configuration({1: "x"}), "config.non_string_key")


def test_unknown_and_missing_fields_at_every_level():
    root_unknown = minimal_configuration()
    root_unknown["expression"] = "python: eval(...)"
    assert_issue(validate_configuration(root_unknown), "field.unknown", "expression")

    non_object_stage = minimal_configuration()
    non_object_stage["stages"][0] = "approval"
    result = validate_configuration(non_object_stage)
    assert_issue(result, "field.type", "stages[0]")

    missing = minimal_configuration()
    del missing["stages"][0]["id"]
    del missing["stages"][0]["name"]
    del missing["stages"][0]["approval_groups"]
    del missing["stages"][0]["on_reject"]
    result = validate_configuration(missing)
    for field in ("id", "name", "approval_groups", "on_reject"):
        assert_issue(result, "field.required", f"stages[0].{field}")

    bad_stage_types = minimal_configuration()
    bad_stage_types["stages"][0]["id"] = 1
    bad_stage_types["stages"][0]["name"] = ""
    bad_stage_types["stages"][0]["approval_groups"] = {}
    bad_stage_types["stages"][0]["on_reject"] = 1
    result = validate_configuration(bad_stage_types)
    assert_issue(result, "field.type", "stages[0].id")
    assert_issue(result, "field.invalid", "stages[0].name")
    assert_issue(result, "field.type", "stages[0].approval_groups")
    assert_issue(result, "field.type", "stages[0].on_reject")

    long_name = minimal_configuration()
    long_name["stages"][0]["name"] = "x" * 256
    assert_issue(validate_configuration(long_name), "field.too_long", "stages[0].name")

    empty_groups = minimal_configuration()
    empty_groups["stages"][0]["approval_groups"] = []
    assert_issue(
        validate_configuration(empty_groups),
        "stage.empty",
        "stages[0].approval_groups",
    )

    non_object_group = minimal_configuration()
    non_object_group["stages"][0]["approval_groups"][0] = "group"
    assert_issue(
        validate_configuration(non_object_group),
        "field.type",
        "stages[0].approval_groups[0]",
    )

    missing_group = minimal_configuration()
    group = missing_group["stages"][0]["approval_groups"][0]
    del group["id"]
    del group["resolver"]
    del group["quorum"]
    result = validate_configuration(missing_group)
    for field in ("id", "resolver", "quorum"):
        assert_issue(
            result,
            "field.required",
            f"stages[0].approval_groups[0].{field}",
        )

    unknown_group = minimal_configuration()
    unknown_group["stages"][0]["approval_groups"][0]["sql"] = "SELECT 1"
    assert_issue(
        validate_configuration(unknown_group),
        "field.unknown",
        "stages[0].approval_groups[0].sql",
    )

    unknown_stage = minimal_configuration()
    unknown_stage["stages"][0]["template"] = "{{ user }}"
    assert_issue(
        validate_configuration(unknown_stage),
        "field.unknown",
        "stages[0].template",
    )


def test_identifier_rules_and_duplicate_ids():
    invalid_ids = ("Approval", "1stage", "has space", "a" * 65, "stage.dot")
    for invalid in invalid_ids:
        config = minimal_configuration()
        config["stages"][0]["id"] = invalid
        result = validate_configuration(config)
        assert_issue(result, "identifier.invalid", "stages[0].id")

        group_config = minimal_configuration()
        group_config["stages"][0]["approval_groups"][0]["id"] = invalid
        assert_issue(
            validate_configuration(group_config),
            "identifier.invalid",
            "stages[0].approval_groups[0].id",
        )

    duplicate_stage = minimal_configuration()
    duplicate_stage["stages"].append(stage("approval"))
    assert_issue(
        validate_configuration(duplicate_stage),
        "identifier.duplicate",
        "stages[1].id",
    )

    duplicate_group = minimal_configuration()
    duplicate_group["stages"][0]["approval_groups"].append(
        copy.deepcopy(duplicate_group["stages"][0]["approval_groups"][0])
    )
    duplicate_group["stages"][0]["group_quorum"] = {"type": "any"}
    assert_issue(
        validate_configuration(duplicate_group),
        "identifier.duplicate",
        "stages[0].approval_groups[1].id",
    )

    cross_level = minimal_configuration()
    cross_level["stages"][0]["approval_groups"][0]["id"] = "approval"
    assert_issue(
        validate_configuration(cross_level),
        "identifier.duplicate",
        "stages[0].approval_groups[0].id",
    )


def test_outcomes_references_resubmission_sla_and_policy():
    config = minimal_configuration()
    config["stages"] = [stage("first"), stage("second", "return_for_correction")]
    config["stages"][1]["return_to_stage_id"] = "first"
    assert validate_configuration(config).valid

    unknown_reference = copy.deepcopy(config)
    unknown_reference["stages"][1]["return_to_stage_id"] = "missing"
    assert_issue(
        validate_configuration(unknown_reference),
        "reference.unknown",
        "stages[1].return_to_stage_id",
    )

    self_reference = copy.deepcopy(config)
    self_reference["stages"][1]["return_to_stage_id"] = "second"
    assert_issue(
        validate_configuration(self_reference),
        "reference.cycle",
        "stages[1].return_to_stage_id",
    )

    forward_reference = copy.deepcopy(config)
    forward_reference["stages"][0]["on_reject"] = "return_for_correction"
    forward_reference["stages"][0]["return_to_stage_id"] = "second"
    assert_issue(
        validate_configuration(forward_reference),
        "reference.cycle",
        "stages[0].return_to_stage_id",
    )

    malformed_reference = copy.deepcopy(config)
    malformed_reference["stages"][1]["return_to_stage_id"] = "Bad Space"
    assert_issue(
        validate_configuration(malformed_reference),
        "identifier.invalid",
        "stages[1].return_to_stage_id",
    )

    non_string_reference = copy.deepcopy(config)
    non_string_reference["stages"][1]["return_to_stage_id"] = 2
    assert_issue(
        validate_configuration(non_string_reference),
        "field.type",
        "stages[1].return_to_stage_id",
    )

    incompatible_reject = minimal_configuration()
    incompatible_reject["stages"][0]["on_reject"] = "reject"
    incompatible_reject["stages"][0]["return_to_stage_id"] = "approval"
    assert_issue(
        validate_configuration(incompatible_reject),
        "outcome.incompatible",
        "stages[0].return_to_stage_id",
    )

    invalid_outcome = minimal_configuration()
    invalid_outcome["stages"][0]["on_reject"] = "auto_approve"
    assert_issue(
        validate_configuration(invalid_outcome),
        "outcome.invalid",
        "stages[0].on_reject",
    )

    incompatible_resubmission = minimal_configuration()
    incompatible_resubmission["stages"][0]["on_reject"] = "reject"
    incompatible_resubmission["stages"][0]["resubmission"] = {"max_attempts": 2}
    assert_issue(
        validate_configuration(incompatible_resubmission),
        "outcome.incompatible",
        "stages[0].resubmission",
    )

    empty_resubmission = minimal_configuration()
    empty_resubmission["stages"][0]["on_reject"] = "return_for_correction"
    empty_resubmission["stages"][0]["resubmission"] = {}
    assert_issue(
        validate_configuration(empty_resubmission),
        "resubmission.empty",
        "stages[0].resubmission",
    )

    for value, code, suffix in (
        (0, "resubmission.out_of_range", "max_attempts"),
        (11, "resubmission.out_of_range", "max_attempts"),
        (True, "field.type", "max_attempts"),
        ("yes", "field.type", "require_comment"),
    ):
        bad = minimal_configuration()
        bad["stages"][0]["on_reject"] = "return_for_correction"
        bad["stages"][0]["resubmission"] = {
            "max_attempts": 2,
            "require_comment": False,
        }
        field = suffix
        bad["stages"][0]["resubmission"][field] = value
        assert_issue(
            validate_configuration(bad),
            code,
            f"stages[0].resubmission.{suffix}",
        )

    unknown_resubmission = minimal_configuration()
    unknown_resubmission["stages"][0]["on_reject"] = "return_for_correction"
    unknown_resubmission["stages"][0]["resubmission"] = {
        "max_attempts": 2,
        "auto_approve": True,
    }
    assert_issue(
        validate_configuration(unknown_resubmission),
        "field.unknown",
        "stages[0].resubmission.auto_approve",
    )

    sla_missing = minimal_configuration()
    sla_missing["stages"][0]["sla"] = {}
    assert_issue(
        validate_configuration(sla_missing),
        "field.required",
        "stages[0].sla.approval_timeout_minutes",
    )

    sla_out_of_range = minimal_configuration()
    sla_out_of_range["stages"][0]["sla"] = {
        "approval_timeout_minutes": 525601,
        "reminder_after_minutes": 0,
        "escalation_after_minutes": -1,
    }
    result = validate_configuration(sla_out_of_range)
    for field in (
        "approval_timeout_minutes",
        "reminder_after_minutes",
        "escalation_after_minutes",
    ):
        assert_issue(result, "sla.out_of_range", f"stages[0].sla.{field}")

    sla_contradiction = minimal_configuration()
    sla_contradiction["stages"][0]["sla"] = {
        "approval_timeout_minutes": 60,
        "reminder_after_minutes": 60,
        "escalation_after_minutes": 60,
    }
    result = validate_configuration(sla_contradiction)
    assert_issue(result, "sla.contradictory", "stages[0].sla.reminder_after_minutes")
    assert_issue(result, "sla.contradictory", "stages[0].sla.escalation_after_minutes")

    sla_types = minimal_configuration()
    sla_types["stages"][0]["sla"] = {
        "approval_timeout_minutes": True,
        "reminder_after_minutes": "30",
        "escalation_after_minutes": "later",
    }
    result = validate_configuration(sla_types)
    for field in (
        "approval_timeout_minutes",
        "reminder_after_minutes",
        "escalation_after_minutes",
    ):
        assert_issue(result, "field.type", f"stages[0].sla.{field}")

    sla_unknown = minimal_configuration()
    sla_unknown["stages"][0]["sla"] = {
        "approval_timeout_minutes": 60,
        "notify_worker": True,
    }
    assert_issue(
        validate_configuration(sla_unknown),
        "field.unknown",
        "stages[0].sla.notify_worker",
    )

    policy_bad = minimal_configuration()
    policy_bad["stages"][0]["policy"] = {
        "allow_reassign": "yes",
        "allow_delegate": 1,
        "mode": "auto",
    }
    result = validate_configuration(policy_bad)
    assert_issue(result, "field.type", "stages[0].policy.allow_reassign")
    assert_issue(result, "field.type", "stages[0].policy.allow_delegate")
    assert_issue(result, "field.unknown", "stages[0].policy.mode")


def test_validation_errors_are_deterministic_and_input_is_unmodified():
    config = minimal_configuration()
    config["stages"][0]["approval_groups"][0]["resolver"] = {
        "type": "authority_holder"
    }
    config["stages"][0]["on_reject"] = "auto_approve"
    config["stages"][0]["condition"] = {"all": []}
    config["stages"][0]["z_unknown"] = 1
    config["stages"][0]["a_unknown"] = 2
    config["z_root_unknown"] = 1
    config["a_root_unknown"] = 2
    original = copy.deepcopy(config)

    first = validate_configuration(config)
    second = validate_configuration(config)
    assert first.as_dict() == second.as_dict()
    assert config == original

    pairs = issue_pairs(first)
    assert ("resolver.deferred", "stages[0].approval_groups[0].resolver.type") in pairs
    assert ("outcome.invalid", "stages[0].on_reject") in pairs
    assert ("guard.empty", "stages[0].condition.all") in pairs
    assert ("field.unknown", "stages[0].a_unknown") in pairs
    assert ("field.unknown", "stages[0].z_unknown") in pairs
    assert ("field.unknown", "a_root_unknown") in pairs
    assert ("field.unknown", "z_root_unknown") in pairs

    reordered = {}
    for key in reversed(list(config.keys())):
        reordered[key] = config[key]
    third = validate_configuration(reordered)
    assert issue_pairs(third) == pairs


# --- Persistence and lifecycle integration --------------------------------


@pytest.fixture()
def wf_data(db):
    tenant = Tenant.objects.create(name="D42 Tenant", slug="d42-tenant")
    org = Organization.objects.create(tenant=tenant, name="D42 Org", code="D42ORG")
    org2 = Organization.objects.create(tenant=tenant, name="D42 Other", code="D42OTHER")
    actor = User.objects.create_user(email="d42-actor@mova.local", password="test-pass")
    definition = WorkflowDefinition.objects.create(
        tenant=tenant,
        organization=org,
        code="D42_APPROVAL",
        domain="procurement",
        transaction_type="requisition",
        name="D42 approval",
    )
    return {
        "tenant": tenant,
        "org": org,
        "org2": org2,
        "actor": actor,
        "definition": definition,
    }


def make_version(definition, configuration, sequence=1, status="draft"):
    return WorkflowVersion.objects.create(
        tenant=definition.tenant,
        organization=definition.organization,
        definition=definition,
        sequence=sequence,
        configuration=configuration,
        status=status,
    )


@pytest.mark.django_db
def test_schema_version_is_persisted_and_database_constrained(wf_data):
    definition = wf_data["definition"]
    version = make_version(definition, minimal_configuration())
    assert version.schema_version == 1

    updated_config = minimal_configuration()
    updated_config["schema_version"] = 7
    version.configuration = updated_config
    version.save()
    version.refresh_from_db()
    assert version.schema_version == 7

    version.schema_version = 8
    with pytest.raises(ValidationError, match="derived from configuration"):
        version.save()
    version.refresh_from_db()
    assert version.schema_version == 7

    no_version_config = minimal_configuration()
    del no_version_config["schema_version"]
    draft = make_version(definition, no_version_config, sequence=2)
    assert draft.schema_version is None

    with pytest.raises(IntegrityError), transaction.atomic():
        WorkflowVersion.objects.filter(pk=draft.pk).update(status="validated")
    draft.refresh_from_db()
    assert draft.status == WorkflowVersion.Status.DRAFT

    with pytest.raises(IntegrityError), transaction.atomic():
        WorkflowVersion.objects.filter(pk=version.pk).update(schema_version=0)
    version.refresh_from_db()
    assert version.schema_version == 7


@pytest.mark.django_db
def test_invalid_configuration_cannot_become_validated_via_model_paths(wf_data):
    definition = wf_data["definition"]
    bad_config = minimal_configuration()
    bad_config["stages"][0]["approval_groups"][0]["resolver"] = {
        "type": "budget_holder"
    }
    draft = make_version(definition, bad_config)
    assert draft.status == WorkflowVersion.Status.DRAFT

    draft.status = WorkflowVersion.Status.VALIDATED
    with pytest.raises(ValidationError) as exc:
        draft.save()
    messages = exc.value.message_dict["configuration"]
    assert any(
        "stages[0].approval_groups[0].resolver.type" in item
        and "resolver.deferred" in item
        for item in messages
    )
    draft.refresh_from_db()
    assert draft.status == WorkflowVersion.Status.DRAFT
    assert draft.schema_version == 1

    draft.status = WorkflowVersion.Status.VALIDATED
    with pytest.raises(ValidationError) as full_clean_exc:
        draft.full_clean()
    assert "configuration" in full_clean_exc.value.message_dict

    with pytest.raises(ValidationError):
        WorkflowVersion.objects.create(
            tenant=wf_data["tenant"],
            organization=wf_data["org"],
            definition=definition,
            sequence=2,
            configuration=bad_config,
            status=WorkflowVersion.Status.VALIDATED,
        )
    assert WorkflowVersion.objects.filter(definition=definition).count() == 1


@pytest.mark.django_db
def test_valid_lifecycle_transitions_and_published_schema_immutability(wf_data):
    definition = wf_data["definition"]
    version = make_version(definition, minimal_configuration())
    version.status = WorkflowVersion.Status.VALIDATED
    version.save()
    version.refresh_from_db()
    assert version.status == WorkflowVersion.Status.VALIDATED
    assert version.schema_version == 1

    original_config = copy.deepcopy(version.configuration)
    invalid_edit = copy.deepcopy(version.configuration)
    invalid_edit["stages"][0]["approval_groups"][0]["resolver"] = {
        "type": "authority_holder"
    }
    version.configuration = invalid_edit
    with pytest.raises(ValidationError):
        version.save()
    version.refresh_from_db()
    assert version.configuration == original_config

    version.status = WorkflowVersion.Status.PUBLISHED
    version.published_at = timezone.now()
    version.published_by = wf_data["actor"]
    version.save()

    version.schema_version = 2
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    assert version.schema_version == 1

    changed_config = copy.deepcopy(version.configuration)
    changed_config["stages"][0]["name"] = "Changed after publication"
    version.configuration = changed_config
    with pytest.raises(ValidationError, match="immutable"):
        version.save()
    version.refresh_from_db()
    assert version.configuration == original_config

    version.status = WorkflowVersion.Status.ACTIVE
    version.activated_at = timezone.now()
    version.activated_by = wf_data["actor"]
    version.save()
    version.refresh_from_db()
    assert version.status == WorkflowVersion.Status.ACTIVE


@pytest.mark.django_db
def test_failed_validation_does_not_write_or_affect_other_organizations(wf_data):
    definition = wf_data["definition"]
    valid = make_version(definition, minimal_configuration())
    valid.status = WorkflowVersion.Status.VALIDATED
    valid.save()

    invalid_config = minimal_configuration()
    invalid_config["stages"][0]["condition"] = {
        "operand": "transaction.amount",
        "operator": "strip_tags",
        "value": 10,
    }
    with pytest.raises(ValidationError):
        make_version(
            definition,
            invalid_config,
            sequence=2,
            status=WorkflowVersion.Status.VALIDATED,
        )
    assert WorkflowVersion.objects.filter(definition=definition).count() == 1
    stored = WorkflowVersion.objects.get(pk=valid.pk)
    assert stored.status == WorkflowVersion.Status.VALIDATED
    assert stored.configuration == minimal_configuration()
    assert not WorkflowVersion.objects.filter(organization=wf_data["org2"]).exists()

    wrong_org = WorkflowVersion(
        tenant=wf_data["tenant"],
        organization=wf_data["org2"],
        definition=definition,
        sequence=2,
        configuration=invalid_config,
        status=WorkflowVersion.Status.VALIDATED,
    )
    with pytest.raises(ValidationError) as exc:
        wrong_org.full_clean()
    assert "definition" in exc.value.message_dict
    assert "configuration" in exc.value.message_dict
    assert WorkflowVersion.objects.filter(organization=wf_data["org2"]).count() == 0


@pytest.mark.django_db
def test_validation_is_side_effect_free_and_runs_no_database_queries(wf_data):
    config = minimal_configuration()
    config["stages"][0]["approval_groups"][0]["resolver"] = {
        "type": "budget_holder"
    }
    original = copy.deepcopy(config)
    definitions_before = WorkflowDefinition.objects.count()
    versions_before = WorkflowVersion.objects.count()

    with CaptureQueriesContext(connection) as captured:
        first = validate_configuration(config)
        second = validate_configuration(config)

    assert len(captured.captured_queries) == 0
    assert first.as_dict() == second.as_dict()
    assert not first.valid
    assert config == original
    assert WorkflowDefinition.objects.count() == definitions_before
    assert WorkflowVersion.objects.count() == versions_before
