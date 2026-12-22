"""Strict, versioned workflow configuration validation (D4.2, ADR-032).

The configuration document is declarative data. It contains no executable
expressions, user or role IDs, database queries or runtime resolver calls.
Validation is deterministic and side-effect-free; it does not prove that an
approver will resolve at runtime or that a workflow will follow any path.

Definition metadata and the stable ``code``/``domain``/``transaction_type``
matcher remain on ``WorkflowDefinition`` (D4.1). This document schema versions
the versioned routing configuration only.

Supported schema version: 1. Unknown fields, unsupported schema versions,
deferred resolver types, unavailable resolvers/operands and contradictory
configuration are rejected with stable codes and field paths.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
SUPPORTED_SCHEMA_VERSIONS = frozenset({SCHEMA_VERSION})

MAX_CONFIGURATION_BYTES = 64 * 1024
MAX_CONFIGURATION_DEPTH = 16
MAX_CONFIGURATION_NODES = 2000
MAX_STAGES = 50
MAX_APPROVAL_GROUPS_PER_STAGE = 20
MAX_GUARD_DEPTH = 4
MAX_GUARD_BRANCHES = 16
MAX_GUARD_NODES_PER_GUARD = 32
MAX_IN_VALUES = 50
MAX_QUORUM_COUNT = 100
MAX_RESUBMISSION_ATTEMPTS = 10
MAX_SLA_MINUTES = 525600  # 365 days; declarative policy only, never a timer
MAX_IDENTIFIER_LENGTH = 64
MAX_NAME_LENGTH = 255
MAX_ROLE_CODE_LENGTH = 64
MAX_CONDITION_CODE_LENGTH = 128

IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")

DOCUMENT_FIELDS = frozenset({"schema_version", "stages"})
STAGE_FIELDS = frozenset(
    {
        "id",
        "name",
        "approval_groups",
        "group_quorum",
        "condition",
        "on_reject",
        "return_to_stage_id",
        "resubmission",
        "sla",
        "policy",
    }
)
GROUP_FIELDS = frozenset({"id", "name", "resolver", "quorum", "condition"})
RESOLVER_FIELDS: dict[str, frozenset[str]] = {
    "unit_manager": frozenset({"type", "ancestor_fallback"}),
    "requester_manager": frozenset({"type"}),
    "role_holder": frozenset({"type", "role_code"}),
    "functional_lead": frozenset({"type"}),
}
SUPPORTED_RESOLVER_TYPES = frozenset(RESOLVER_FIELDS)
DEFERRED_RESOLVER_TYPES = frozenset({"authority_holder", "budget_holder"})
SINGLE_APPROVER_RESOLVERS = frozenset({"unit_manager", "requester_manager"})

QUORUM_TYPES = frozenset({"any", "all", "count", "percentage"})
QUORUM_FIELDS = frozenset({"type", "count", "percentage"})
ON_REJECT_CHOICES = frozenset({"reject", "return_for_correction"})
RESUBMISSION_FIELDS = frozenset({"max_attempts", "require_comment"})
SLA_FIELDS = frozenset(
    {
        "approval_timeout_minutes",
        "reminder_after_minutes",
        "escalation_after_minutes",
    }
)
POLICY_FIELDS = frozenset({"allow_reassign", "allow_delegate"})

OPERAND_TYPES: dict[str, str] = {
    "transaction.amount": "number",
    "transaction.category": "code",
    "transaction.project": "code",
    "transaction.site": "code",
    "transaction.department": "code",
    "transaction.cost_centre": "code",
}
NUMERIC_OPERATORS = ("eq", "neq", "lt", "lte", "gt", "gte")
CODE_OPERATORS = ("eq", "neq", "in", "not_in")
ALL_OPERATORS = frozenset(NUMERIC_OPERATORS) | frozenset(CODE_OPERATORS)
GUARD_LEAF_FIELDS = frozenset({"operand", "operator", "value"})


@dataclass(frozen=True)
class ValidationIssue:
    """One stable, field-addressed validation error."""

    code: str
    path: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "path": self.path, "message": self.message}


@dataclass(frozen=True)
class ValidationResult:
    """Stable result contract returned by configuration validation."""

    valid: bool
    schema_version: int | None
    issues: tuple[ValidationIssue, ...] = ()

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return self.issues

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.issues)

    def as_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "schema_version": self.schema_version,
            "issues": [issue.as_dict() for issue in self.issues],
        }


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_configuration(configuration: Any) -> ValidationResult:
    """Validate a workflow configuration document. Never mutates input."""

    validator = _ConfigurationValidator()
    validator.run(configuration)
    return ValidationResult(
        valid=not validator.issues,
        schema_version=validator.schema_version,
        issues=tuple(validator.issues),
    )


class _ConfigurationValidator:
    def __init__(self) -> None:
        self.issues: list[ValidationIssue] = []
        self.schema_version: int | None = None
        self._guard_nodes = 0

    def add(self, path: str, code: str, message: str) -> None:
        self.issues.append(ValidationIssue(code=code, path=path, message=message))

    @staticmethod
    def _field_path(path: str, key: Any) -> str:
        key_text = str(key)
        return key_text if path == "$" else f"{path}.{key_text}"

    @staticmethod
    def _index_path(path: str, index: int) -> str:
        return f"{path}[{index}]"

    def run(self, configuration: Any) -> None:
        if not isinstance(configuration, dict):
            self.add("$", "document.type", "Configuration must be a JSON object.")
            return
        if not self._check_limits(configuration):
            return
        self._validate_document(configuration)

    def _check_limits(self, configuration: dict) -> bool:
        try:
            encoded = json.dumps(
                configuration,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError):
            self.add(
                "$",
                "config.not_serializable",
                "Configuration must contain only finite JSON values with string keys.",
            )
            return False
        if len(encoded.encode("utf-8")) > MAX_CONFIGURATION_BYTES:
            self.add(
                "$",
                "config.too_large",
                f"Configuration exceeds the {MAX_CONFIGURATION_BYTES}-byte size limit.",
            )
            return False

        node_count = 0

        def visit(value: Any, path: str, depth: int) -> bool:
            nonlocal node_count
            node_count += 1
            if node_count > MAX_CONFIGURATION_NODES:
                self.add(
                    "$",
                    "config.too_complex",
                    f"Configuration exceeds the {MAX_CONFIGURATION_NODES}-node limit.",
                )
                return False
            if depth > MAX_CONFIGURATION_DEPTH:
                self.add(
                    path,
                    "config.too_deep",
                    f"Configuration nesting exceeds the {MAX_CONFIGURATION_DEPTH}-level limit.",
                )
                return False
            if isinstance(value, dict):
                for key in sorted(value, key=lambda item: str(item)):
                    key_path = self._field_path(path, key)
                    if not isinstance(key, str):
                        self.add(
                            key_path,
                            "config.non_string_key",
                            "Configuration objects may contain only string keys.",
                        )
                        return False
                    if not visit(value[key], key_path, depth + 1):
                        return False
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    item_path = self._index_path(path, index)
                    if not visit(item, item_path, depth + 1):
                        return False
            return True

        return visit(configuration, "$", 0)

    def _check_unknown_fields(
        self, value: dict, allowed: frozenset[str], path: str
    ) -> None:
        for key in sorted((key for key in value if key not in allowed), key=lambda item: str(item)):
            self.add(
                self._field_path(path, key),
                "field.unknown",
                f"Unknown field '{key}' is not allowed here.",
            )

    def _validate_document(self, configuration: dict) -> None:
        if "schema_version" not in configuration:
            self.add("schema_version", "field.required", "schema_version is required.")
        else:
            version = configuration["schema_version"]
            if not _is_int(version):
                self.add(
                    "schema_version",
                    "field.type",
                    "schema_version must be an integer.",
                )
            else:
                self.schema_version = version
                if version not in SUPPORTED_SCHEMA_VERSIONS:
                    supported = ", ".join(str(item) for item in sorted(SUPPORTED_SCHEMA_VERSIONS))
                    self.add(
                        "schema_version",
                        "schema_version.unsupported",
                        f"Unsupported schema_version {version}; supported: {supported}.",
                    )

        if "stages" not in configuration:
            self.add("stages", "field.required", "stages is required.")
        elif not isinstance(configuration["stages"], list):
            self.add("stages", "field.type", "stages must be a list of stage objects.")
        else:
            stages = configuration["stages"]
            if not stages:
                self.add("stages", "stages.empty", "At least one workflow stage is required.")
            elif len(stages) > MAX_STAGES:
                self.add(
                    "stages",
                    "stages.too_many",
                    f"A workflow configuration supports at most {MAX_STAGES} stages.",
                )
            else:
                self._validate_stages(stages)

        self._check_unknown_fields(configuration, DOCUMENT_FIELDS, "$")

    def _validate_stages(self, stages: list) -> None:
        stage_index: dict[str, int] = {}
        for index, stage in enumerate(stages):
            if not isinstance(stage, dict):
                continue
            stage_id = stage.get("id")
            if (
                isinstance(stage_id, str)
                and stage_id not in stage_index
                and len(stage_id) <= MAX_IDENTIFIER_LENGTH
                and IDENTIFIER_RE.match(stage_id)
            ):
                stage_index[stage_id] = index

        seen_identifiers: set[str] = set()
        for index, stage in enumerate(stages):
            self._validate_stage(stages, stage, index, stage_index, seen_identifiers)

    def _validate_stage(
        self,
        stages: list,
        stage: Any,
        index: int,
        stage_index: dict[str, int],
        seen_identifiers: set[str],
    ) -> None:
        path = self._index_path("stages", index)
        if not isinstance(stage, dict):
            self.add(path, "field.type", "Stage must be an object.")
            return

        self._validate_identifier(stage, path, "Stage", seen_identifiers)

        if "name" not in stage:
            self.add(f"{path}.name", "field.required", "Stage name is required.")
        else:
            self._validate_name(stage["name"], f"{path}.name", "Stage name")

        group_count = 0
        if "approval_groups" not in stage:
            self.add(
                f"{path}.approval_groups",
                "field.required",
                "At least one approval group is required.",
            )
        elif not isinstance(stage["approval_groups"], list):
            self.add(
                f"{path}.approval_groups",
                "field.type",
                "approval_groups must be a list.",
            )
        else:
            groups = stage["approval_groups"]
            if not groups:
                self.add(
                    f"{path}.approval_groups",
                    "stage.empty",
                    "A workflow stage must contain at least one approval group.",
                )
            elif len(groups) > MAX_APPROVAL_GROUPS_PER_STAGE:
                self.add(
                    f"{path}.approval_groups",
                    "stage.too_many_groups",
                    f"A stage supports at most {MAX_APPROVAL_GROUPS_PER_STAGE} approval groups.",
                )
            else:
                group_count = len(groups)
                for group_index, group in enumerate(groups):
                    self._validate_group(
                        group,
                        self._index_path(f"{path}.approval_groups", group_index),
                        seen_identifiers,
                    )

        if "group_quorum" in stage:
            self._validate_quorum(
                stage["group_quorum"],
                f"{path}.group_quorum",
                capacity=group_count if group_count else None,
                capacity_code="quorum.exceeds_group_count",
                capacity_message=(
                    f"Group quorum count cannot exceed the {group_count} configured "
                    "approval group(s)."
                ),
            )
        elif group_count > 1:
            self.add(
                f"{path}.group_quorum",
                "field.required",
                "group_quorum is required when a stage has multiple approval groups.",
            )

        if "condition" in stage:
            self._validate_condition(stage["condition"], f"{path}.condition")

        on_reject = stage.get("on_reject")
        on_reject_valid = False
        if "on_reject" not in stage:
            self.add(f"{path}.on_reject", "field.required", "on_reject is required.")
        elif not isinstance(on_reject, str):
            self.add(f"{path}.on_reject", "field.type", "on_reject must be a string.")
        elif on_reject not in ON_REJECT_CHOICES:
            choices = ", ".join(sorted(ON_REJECT_CHOICES))
            self.add(
                f"{path}.on_reject",
                "outcome.invalid",
                f"on_reject must be one of: {choices}.",
            )
        else:
            on_reject_valid = True

        if "return_to_stage_id" in stage:
            self._validate_return_reference(
                stage["return_to_stage_id"],
                path,
                index,
                stage_index,
                on_reject if on_reject_valid else None,
            )

        if "resubmission" in stage:
            if on_reject_valid and on_reject != "return_for_correction":
                self.add(
                    f"{path}.resubmission",
                    "outcome.incompatible",
                    "Resubmission configuration requires on_reject = return_for_correction.",
                )
            self._validate_resubmission(stage["resubmission"], f"{path}.resubmission")

        if "sla" in stage:
            self._validate_sla(stage["sla"], f"{path}.sla")
        if "policy" in stage:
            self._validate_policy(stage["policy"], f"{path}.policy")

        self._check_unknown_fields(stage, STAGE_FIELDS, path)

    def _validate_identifier(
        self,
        value: dict,
        path: str,
        label: str,
        seen_identifiers: set[str],
    ) -> None:
        id_path = f"{path}.id"
        if "id" not in value:
            self.add(id_path, "field.required", f"{label} id is required.")
            return
        identifier = value["id"]
        if not isinstance(identifier, str):
            self.add(id_path, "field.type", f"{label} id must be a string.")
            return
        if not (
            1 <= len(identifier) <= MAX_IDENTIFIER_LENGTH and IDENTIFIER_RE.match(identifier)
        ):
            self.add(
                id_path,
                "identifier.invalid",
                f"{label} id must start with a lowercase letter and use lowercase letters, "
                "digits, '_' or '-' (maximum 64 characters).",
            )
            return
        if identifier in seen_identifiers:
            self.add(
                id_path,
                "identifier.duplicate",
                f"{label} id '{identifier}' is already used in this configuration.",
            )
            return
        seen_identifiers.add(identifier)

    def _validate_name(self, value: Any, path: str, label: str) -> None:
        if not isinstance(value, str):
            self.add(path, "field.type", f"{label} must be a string.")
        elif not value.strip():
            self.add(path, "field.invalid", f"{label} must not be blank.")
        elif len(value) > MAX_NAME_LENGTH:
            self.add(
                path,
                "field.too_long",
                f"{label} must be at most {MAX_NAME_LENGTH} characters.",
            )

    def _validate_group(
        self,
        group: Any,
        path: str,
        seen_identifiers: set[str],
    ) -> None:
        if not isinstance(group, dict):
            self.add(path, "field.type", "Approval group must be an object.")
            return

        self._validate_identifier(group, path, "Approval group", seen_identifiers)
        if "name" in group:
            self._validate_name(group["name"], f"{path}.name", "Approval group name")

        resolver_type: str | None = None
        if "resolver" not in group:
            self.add(f"{path}.resolver", "field.required", "A resolver is required.")
        else:
            resolver_type = self._validate_resolver(
                group["resolver"], f"{path}.resolver"
            )

        if "quorum" not in group:
            self.add(f"{path}.quorum", "field.required", "A quorum rule is required.")
        else:
            capacity = 1 if resolver_type in SINGLE_APPROVER_RESOLVERS else None
            self._validate_quorum(
                group["quorum"],
                f"{path}.quorum",
                capacity=capacity,
                capacity_code="quorum.exceeds_resolver_capacity",
                capacity_message=(
                    f"Resolver '{resolver_type}' can resolve only one approver; "
                    "quorum count must be 1."
                ),
            )

        if "condition" in group:
            self._validate_condition(group["condition"], f"{path}.condition")

        self._check_unknown_fields(group, GROUP_FIELDS, path)

    def _validate_resolver(self, resolver: Any, path: str) -> str | None:
        if not isinstance(resolver, dict):
            self.add(path, "field.type", "Resolver must be an object.")
            return None
        if "type" not in resolver:
            self.add(f"{path}.type", "field.required", "Resolver type is required.")
            self._check_unknown_fields(resolver, frozenset({"type"}), path)
            return None
        resolver_type = resolver["type"]
        if not isinstance(resolver_type, str):
            self.add(f"{path}.type", "field.type", "Resolver type must be a string.")
            return None
        if resolver_type in DEFERRED_RESOLVER_TYPES:
            self.add(
                f"{path}.type",
                "resolver.deferred",
                f"Resolver '{resolver_type}' is deferred until ADR-031 ApprovalAuthority "
                "is implemented and is not supported in schema_version 1.",
            )
            return None
        if resolver_type not in SUPPORTED_RESOLVER_TYPES:
            self.add(
                f"{path}.type",
                "resolver.unsupported",
                f"Resolver '{resolver_type}' is not supported in schema_version 1.",
            )
            return None

        if resolver_type == "unit_manager" and "ancestor_fallback" in resolver:
            if not isinstance(resolver["ancestor_fallback"], bool):
                self.add(
                    f"{path}.ancestor_fallback",
                    "field.type",
                    "ancestor_fallback must be a boolean.",
                )
        elif resolver_type == "role_holder":
            if "role_code" not in resolver:
                self.add(f"{path}.role_code", "field.required", "role_code is required.")
            elif not isinstance(resolver["role_code"], str):
                self.add(f"{path}.role_code", "field.type", "role_code must be a string.")
            elif not (
                1 <= len(resolver["role_code"]) <= MAX_ROLE_CODE_LENGTH
                and CODE_RE.match(resolver["role_code"])
            ):
                self.add(
                    f"{path}.role_code",
                    "field.invalid",
                    "role_code must be a stable code using letters, digits, '_', '.', ':' or '-' "
                    "(maximum 64 characters).",
                )

        self._check_unknown_fields(resolver, RESOLVER_FIELDS[resolver_type], path)
        return resolver_type

    def _validate_quorum(
        self,
        quorum: Any,
        path: str,
        *,
        capacity: int | None,
        capacity_code: str,
        capacity_message: str,
    ) -> None:
        if not isinstance(quorum, dict):
            self.add(path, "field.type", "Quorum must be an object.")
            return
        quorum_type = quorum.get("type")
        valid_type = isinstance(quorum_type, str) and quorum_type in QUORUM_TYPES
        if "type" not in quorum:
            self.add(f"{path}.type", "field.required", "Quorum type is required.")
        elif not isinstance(quorum_type, str):
            self.add(f"{path}.type", "field.type", "Quorum type must be a string.")
        elif not valid_type:
            choices = ", ".join(sorted(QUORUM_TYPES))
            self.add(
                f"{path}.type",
                "quorum.type.unsupported",
                f"Quorum type must be one of: {choices}.",
            )

        if valid_type:
            if quorum_type in {"any", "all"}:
                for extra in ("count", "percentage"):
                    if extra in quorum:
                        self.add(
                            f"{path}.{extra}",
                            "quorum.contradictory",
                            f"Quorum type '{quorum_type}' does not accept '{extra}'.",
                        )
            elif quorum_type == "count":
                if "percentage" in quorum:
                    self.add(
                        f"{path}.percentage",
                        "quorum.contradictory",
                        "Quorum type 'count' does not accept 'percentage'.",
                    )
                if "count" not in quorum:
                    self.add(f"{path}.count", "field.required", "count is required.")
                else:
                    count = quorum["count"]
                    if not _is_int(count):
                        self.add(f"{path}.count", "field.type", "count must be an integer.")
                    elif count < 1 or count > MAX_QUORUM_COUNT:
                        self.add(
                            f"{path}.count",
                            "quorum.out_of_range",
                            f"count must be between 1 and {MAX_QUORUM_COUNT}.",
                        )
                    elif capacity is not None and count > capacity:
                        self.add(f"{path}.count", capacity_code, capacity_message)
            else:  # percentage
                if "count" in quorum:
                    self.add(
                        f"{path}.count",
                        "quorum.contradictory",
                        "Quorum type 'percentage' does not accept 'count'.",
                    )
                if "percentage" not in quorum:
                    self.add(
                        f"{path}.percentage",
                        "field.required",
                        "percentage is required.",
                    )
                else:
                    percentage = quorum["percentage"]
                    if not _is_int(percentage):
                        self.add(
                            f"{path}.percentage",
                            "field.type",
                            "percentage must be an integer.",
                        )
                    elif percentage < 1 or percentage > 100:
                        self.add(
                            f"{path}.percentage",
                            "quorum.out_of_range",
                            "percentage must be between 1 and 100.",
                        )

        self._check_unknown_fields(quorum, QUORUM_FIELDS, path)

    def _validate_condition(self, condition: Any, path: str) -> None:
        self._guard_nodes = 0
        self._validate_guard(condition, path, depth=1)

    def _validate_guard(self, guard: Any, path: str, depth: int) -> None:
        self._guard_nodes += 1
        if self._guard_nodes > MAX_GUARD_NODES_PER_GUARD:
            self.add(
                path,
                "guard.too_complex",
                f"A condition guard supports at most {MAX_GUARD_NODES_PER_GUARD} nodes.",
            )
            return
        if depth > MAX_GUARD_DEPTH:
            self.add(
                path,
                "guard.too_deep",
                f"Condition guard nesting exceeds the {MAX_GUARD_DEPTH}-level limit.",
            )
            return
        if not isinstance(guard, dict):
            self.add(path, "guard.type", "Condition guard must be an object.")
            return
        if not guard:
            self.add(path, "guard.empty", "Condition guard must not be empty.")
            return

        if "all" in guard or "any" in guard:
            if len(guard) != 1:
                self.add(
                    path,
                    "guard.shape",
                    "A composite guard must contain exactly one of 'all' or 'any' and no leaf "
                    "fields.",
                )
                return
            combinator = "all" if "all" in guard else "any"
            branch_path = f"{path}.{combinator}"
            branches = guard[combinator]
            if not isinstance(branches, list):
                self.add(branch_path, "field.type", f"{combinator} must be a list of guards.")
                return
            if not branches:
                self.add(
                    branch_path,
                    "guard.empty",
                    f"{combinator} must contain at least one guard.",
                )
                return
            if len(branches) > MAX_GUARD_BRANCHES:
                self.add(
                    branch_path,
                    "guard.too_many",
                    f"{combinator} supports at most {MAX_GUARD_BRANCHES} branches.",
                )
                return
            for index, branch in enumerate(branches):
                self._validate_guard(
                    branch, self._index_path(branch_path, index), depth + 1
                )
            return

        for required_field in ("operand", "operator", "value"):
            if required_field not in guard:
                self.add(
                    f"{path}.{required_field}",
                    "field.required",
                    f"{required_field} is required in a condition guard.",
                )
        self._check_unknown_fields(guard, GUARD_LEAF_FIELDS, path)

        operand_type: str | None = None
        if "operand" in guard:
            operand = guard["operand"]
            if not isinstance(operand, str):
                self.add(f"{path}.operand", "field.type", "operand must be a string.")
            elif operand not in OPERAND_TYPES:
                self.add(
                    f"{path}.operand",
                    "guard.operand.unsupported",
                    f"Condition operand '{operand}' is not supported in schema_version 1.",
                )
            else:
                operand_type = OPERAND_TYPES[operand]

        operator: str | None = None
        operator_compatible = False
        if "operator" in guard:
            candidate = guard["operator"]
            if not isinstance(candidate, str):
                self.add(f"{path}.operator", "field.type", "operator must be a string.")
            elif candidate not in ALL_OPERATORS:
                self.add(
                    f"{path}.operator",
                    "guard.operator.unsupported",
                    f"Condition operator '{candidate}' is not supported.",
                )
            elif operand_type is not None:
                allowed_operators = (
                    NUMERIC_OPERATORS if operand_type == "number" else CODE_OPERATORS
                )
                if candidate not in allowed_operators:
                    self.add(
                        f"{path}.operator",
                        "guard.operator.incompatible",
                        f"Operator '{candidate}' is not valid for {operand_type} operand "
                        f"'{guard['operand']}'.",
                    )
                else:
                    operator = candidate
                    operator_compatible = True

        if "value" in guard and operand_type is not None and operator_compatible:
            self._validate_guard_value(
                guard["value"],
                f"{path}.value",
                operand_type=operand_type,
                operator=operator or "",
            )

    def _validate_guard_value(
        self,
        value: Any,
        path: str,
        *,
        operand_type: str,
        operator: str,
    ) -> None:
        if operand_type == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                self.add(path, "guard.value.type", "Value must be a finite number.")
            elif isinstance(value, float) and not (value == value and abs(value) != float("inf")):
                self.add(path, "guard.value.type", "Value must be a finite number.")
            return

        if operator in {"eq", "neq"}:
            if not isinstance(value, str):
                self.add(path, "guard.value.type", "Value must be a stable code string.")
            elif not _valid_code_value(value):
                self.add(
                    path,
                    "guard.value.invalid",
                    "Value must be a stable code using letters, digits, '_', '.', ':' or '-' "
                    "(maximum 128 characters).",
                )
            return

        if not isinstance(value, list):
            self.add(path, "guard.value.type", "Value must be a list of stable codes.")
            return
        if not value:
            self.add(path, "guard.value.empty", "Value list must contain at least one code.")
            return
        if len(value) > MAX_IN_VALUES:
            self.add(
                path,
                "guard.value.too_many",
                f"Value list supports at most {MAX_IN_VALUES} codes.",
            )
            return
        seen: set[str] = set()
        for index, item in enumerate(value):
            item_path = self._index_path(path, index)
            if not isinstance(item, str):
                self.add(item_path, "guard.value.type", "Each value must be a stable code string.")
            elif not _valid_code_value(item):
                self.add(
                    item_path,
                    "guard.value.invalid",
                    "Each value must be a stable code using letters, digits, '_', '.', ':' or '-' "
                    "(maximum 128 characters).",
                )
            elif item in seen:
                self.add(
                    item_path,
                    "guard.value.duplicate",
                    f"Duplicate value '{item}' in condition list.",
                )
            else:
                seen.add(item)

    def _validate_return_reference(
        self,
        value: Any,
        stage_path: str,
        stage_position: int,
        stage_index: dict[str, int],
        on_reject: str | None,
    ) -> None:
        path = f"{stage_path}.return_to_stage_id"
        if not isinstance(value, str):
            self.add(path, "field.type", "return_to_stage_id must be a string.")
            return
        if not (
            1 <= len(value) <= MAX_IDENTIFIER_LENGTH and IDENTIFIER_RE.match(value)
        ):
            self.add(
                path,
                "identifier.invalid",
                "return_to_stage_id must be a valid stage identifier.",
            )
            return
        if on_reject is not None and on_reject != "return_for_correction":
            self.add(
                path,
                "outcome.incompatible",
                "return_to_stage_id is only allowed when on_reject = return_for_correction.",
            )
        if on_reject != "return_for_correction":
            return
        target_position = stage_index.get(value)
        if target_position is None:
            self.add(
                path,
                "reference.unknown",
                f"Referenced stage '{value}' does not exist.",
            )
        elif target_position >= stage_position:
            self.add(
                path,
                "reference.cycle",
                "return_to_stage_id must refer to an earlier stage; self, forward and circular "
                "references are not allowed.",
            )

    def _validate_resubmission(self, value: Any, path: str) -> None:
        if not isinstance(value, dict):
            self.add(path, "field.type", "resubmission must be an object.")
            return
        if not value:
            self.add(
                path,
                "resubmission.empty",
                "resubmission must configure max_attempts and/or require_comment.",
            )
        if "max_attempts" in value:
            attempts = value["max_attempts"]
            if not _is_int(attempts):
                self.add(f"{path}.max_attempts", "field.type", "max_attempts must be an integer.")
            elif attempts < 1 or attempts > MAX_RESUBMISSION_ATTEMPTS:
                self.add(
                    f"{path}.max_attempts",
                    "resubmission.out_of_range",
                    f"max_attempts must be between 1 and {MAX_RESUBMISSION_ATTEMPTS}.",
                )
        if "require_comment" in value and not isinstance(value["require_comment"], bool):
            self.add(
                f"{path}.require_comment",
                "field.type",
                "require_comment must be a boolean.",
            )
        self._check_unknown_fields(value, RESUBMISSION_FIELDS, path)

    def _validate_sla(self, value: Any, path: str) -> None:
        if not isinstance(value, dict):
            self.add(path, "field.type", "sla must be an object.")
            return
        timeout: int | None = None
        if "approval_timeout_minutes" not in value:
            self.add(
                f"{path}.approval_timeout_minutes",
                "field.required",
                "approval_timeout_minutes is required.",
            )
        else:
            raw_timeout = value["approval_timeout_minutes"]
            if not _is_int(raw_timeout):
                self.add(
                    f"{path}.approval_timeout_minutes",
                    "field.type",
                    "approval_timeout_minutes must be an integer.",
                )
            elif raw_timeout < 1 or raw_timeout > MAX_SLA_MINUTES:
                self.add(
                    f"{path}.approval_timeout_minutes",
                    "sla.out_of_range",
                    f"approval_timeout_minutes must be between 1 and {MAX_SLA_MINUTES}.",
                )
            else:
                timeout = raw_timeout

        reminder: int | None = None
        if "reminder_after_minutes" in value:
            raw_reminder = value["reminder_after_minutes"]
            if not _is_int(raw_reminder):
                self.add(
                    f"{path}.reminder_after_minutes",
                    "field.type",
                    "reminder_after_minutes must be an integer.",
                )
            elif raw_reminder < 1 or raw_reminder > MAX_SLA_MINUTES:
                self.add(
                    f"{path}.reminder_after_minutes",
                    "sla.out_of_range",
                    f"reminder_after_minutes must be between 1 and {MAX_SLA_MINUTES}.",
                )
            else:
                reminder = raw_reminder
                if timeout is not None and reminder >= timeout:
                    self.add(
                        f"{path}.reminder_after_minutes",
                        "sla.contradictory",
                        "reminder_after_minutes must be earlier than approval_timeout_minutes.",
                    )

        if "escalation_after_minutes" in value:
            raw_escalation = value["escalation_after_minutes"]
            if not _is_int(raw_escalation):
                self.add(
                    f"{path}.escalation_after_minutes",
                    "field.type",
                    "escalation_after_minutes must be an integer.",
                )
            elif raw_escalation < 1 or raw_escalation > MAX_SLA_MINUTES:
                self.add(
                    f"{path}.escalation_after_minutes",
                    "sla.out_of_range",
                    f"escalation_after_minutes must be between 1 and {MAX_SLA_MINUTES}.",
                )
            elif timeout is not None and raw_escalation <= timeout:
                self.add(
                    f"{path}.escalation_after_minutes",
                    "sla.contradictory",
                    "escalation_after_minutes must be later than approval_timeout_minutes.",
                )

        self._check_unknown_fields(value, SLA_FIELDS, path)

    def _validate_policy(self, value: Any, path: str) -> None:
        if not isinstance(value, dict):
            self.add(path, "field.type", "policy must be an object.")
            return
        for field in ("allow_reassign", "allow_delegate"):
            if field in value and not isinstance(value[field], bool):
                self.add(f"{path}.{field}", "field.type", f"{field} must be a boolean.")
        self._check_unknown_fields(value, POLICY_FIELDS, path)


def _valid_code_value(value: str) -> bool:
    return (
        1 <= len(value) <= MAX_CONDITION_CODE_LENGTH and CODE_RE.match(value) is not None
    )
