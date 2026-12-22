"""Deterministic, side-effect-free workflow simulation (D4.3, ADR-032).

Simulation evaluates a stored workflow-version configuration against an explicit
transaction/requester context and an explicit ``as_of`` instant. It resolves the
supported approver rules through read-only Platform Core adapters, applies
synthetic approval decisions, and reports the proposed route.

It is not a workflow engine. It creates no workflow instances, approval tasks,
inbox records, assignments, business transactions, audit/outbox events,
notifications, timers or scheduled jobs. It performs no network calls and uses
no generated identifiers, wall-clock timestamps or environment-dependent
decisions. The same input always produces the same result.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.workflow.models import WorkflowDefinition, WorkflowVersion
from platform_core.workflow.resolvers import (
    AMBIGUOUS,
    INSUFFICIENT_CONTEXT,
    INVALID,
    NO_MATCH,
    NOT_EVALUATED,
    UNSUPPORTED,
    ResolverResult,
    resolve_group_resolver,
)
from platform_core.workflow.validation import (
    ValidationIssue,
    validate_configuration,
)

STATUS_COMPLETED = "completed"
STATUS_INVALID_CONFIGURATION = "invalid_configuration"
STATUS_INVALID_CONTEXT = "invalid_context"
STATUS_BLOCKED = "blocked"

ROUTE_APPROVED = "approved"
ROUTE_REJECTED = "rejected"
ROUTE_RETURNED = "returned"
ROUTE_INCOMPLETE = "incomplete"
ROUTE_NOT_STARTED = "not_started"

CONDITION_MATCHED = "matched"
CONDITION_NOT_MATCHED = "not_matched"
CONDITION_INSUFFICIENT = "insufficient_context"
CONDITION_INVALID = "invalid"

GROUP_APPROVED = "approved"
GROUP_REJECTED = "rejected"
GROUP_SKIPPED = "skipped"
GROUP_BLOCKED = "blocked"
GROUP_QUORUM_NOT_MET = "quorum_not_met"

STAGE_APPROVED = "approved"
STAGE_REJECTED = "rejected"
STAGE_SKIPPED = "skipped"
STAGE_BLOCKED = "blocked"
STAGE_QUORUM_NOT_MET = "quorum_not_met"

DECISION_APPROVE = "approve"
DECISION_REJECT = "reject"
DECISION_ABSTAIN = "abstain"
DECISION_VALUES = frozenset({DECISION_APPROVE, DECISION_REJECT, DECISION_ABSTAIN})


@dataclass(frozen=True)
class SimulationIssue:
    """One stable, field-addressed simulation error or warning."""

    code: str
    path: str
    message: str
    severity: str

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "path": self.path,
            "message": self.message,
            "severity": self.severity,
        }


@dataclass(frozen=True)
class RequesterContext:
    user_id: UUID


@dataclass(frozen=True)
class TransactionContext:
    """Representative transaction attributes supplied by the caller.

    ``unit_id`` is resolver context and is not a guard operand. The remaining
    fields are the typed operands supported by the D4.2 guard grammar.
    """

    amount: Decimal | int | float | None = None
    category: str | None = None
    project: str | None = None
    site: str | None = None
    department: str | None = None
    cost_centre: str | None = None
    unit_id: UUID | None = None


@dataclass(frozen=True)
class SimulationInput:
    """Typed input for one deterministic simulation run."""

    tenant_id: UUID
    organization_id: UUID
    definition_id: UUID
    version_id: UUID
    version_sequence: int
    configuration: Mapping[str, Any]
    schema_version: int
    transaction: TransactionContext
    requester: RequesterContext
    as_of: datetime
    decisions: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    resubmission_attempts: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ConditionResult:
    status: str
    path: str
    operand: str | None = None
    operator: str | None = None
    value: Any = None
    branches: tuple[ConditionResult, ...] = ()
    message: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "path": self.path,
            "operand": self.operand,
            "operator": self.operator,
            "value": _json_value(self.value),
            "branches": [branch.as_dict() for branch in self.branches],
            "message": self.message,
        }


@dataclass(frozen=True)
class QuorumResult:
    type: str
    required: int
    eligible: int
    approved: int
    rejected: int
    abstained: int
    status: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "required": self.required,
            "eligible": self.eligible,
            "approved": self.approved,
            "rejected": self.rejected,
            "abstained": self.abstained,
            "status": self.status,
        }


@dataclass(frozen=True)
class GroupResult:
    id: str
    name: str | None
    status: str
    condition: ConditionResult | None
    resolver: Mapping[str, Any]
    resolver_outcome: ResolverResult
    quorum: QuorumResult | None
    decision_counts: Mapping[str, int]
    issues: tuple[SimulationIssue, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "condition": self.condition.as_dict() if self.condition else None,
            "resolver": _json_value(self.resolver),
            "resolver_outcome": self.resolver_outcome.as_dict(),
            "quorum": self.quorum.as_dict() if self.quorum else None,
            "decision_counts": dict(self.decision_counts),
            "issues": [issue.as_dict() for issue in self.issues],
        }


@dataclass(frozen=True)
class StageResult:
    id: str
    name: str
    order: int
    status: str
    condition: ConditionResult | None
    groups: tuple[GroupResult, ...]
    group_quorum: QuorumResult | None
    on_reject: str
    return_to_stage_id: str | None
    resubmission: Mapping[str, Any] | None
    sla: Mapping[str, Any] | None
    policy: Mapping[str, Any] | None
    issues: tuple[SimulationIssue, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "order": self.order,
            "status": self.status,
            "condition": self.condition.as_dict() if self.condition else None,
            "groups": [group.as_dict() for group in self.groups],
            "group_quorum": self.group_quorum.as_dict() if self.group_quorum else None,
            "on_reject": self.on_reject,
            "return_to_stage_id": self.return_to_stage_id,
            "resubmission": _json_value(self.resubmission),
            "sla": _json_value(self.sla),
            "policy": _json_value(self.policy),
            "issues": [issue.as_dict() for issue in self.issues],
        }


@dataclass(frozen=True)
class SimulationResult:
    status: str
    route_outcome: str
    schema_version: int | None
    definition_id: UUID | None
    version_id: UUID | None
    version_sequence: int | None
    as_of: datetime | None
    stages: tuple[StageResult, ...] = ()
    rejection: Mapping[str, Any] | None = None
    warnings: tuple[SimulationIssue, ...] = ()
    errors: tuple[SimulationIssue, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "route_outcome": self.route_outcome,
            "schema_version": self.schema_version,
            "definition_id": str(self.definition_id) if self.definition_id else None,
            "version_id": str(self.version_id) if self.version_id else None,
            "version_sequence": self.version_sequence,
            "as_of": _json_value(self.as_of),
            "stages": [stage.as_dict() for stage in self.stages],
            "rejection": _json_value(self.rejection),
            "warnings": [issue.as_dict() for issue in self.warnings],
            "errors": [issue.as_dict() for issue in self.errors],
        }


def simulate_workflow(simulation_input: SimulationInput) -> SimulationResult:
    """Evaluate one workflow configuration without side effects."""

    if not isinstance(simulation_input, SimulationInput):
        raise TypeError("simulation_input must be a SimulationInput instance.")

    validation = validate_configuration(simulation_input.configuration)
    if not validation.valid:
        return _invalid_configuration_result(simulation_input, validation.issues)

    context_errors = _validate_scalar_context(simulation_input)
    if context_errors:
        return _invalid_context_result(simulation_input, context_errors)

    context_errors, definition, version = _load_persisted_context(simulation_input)
    if context_errors:
        return _invalid_context_result(simulation_input, context_errors)

    assert definition is not None
    assert version is not None
    if simulation_input.schema_version != validation.schema_version:
        return _invalid_context_result(
            simulation_input,
            [
                _error(
                    "context.schema_version_mismatch",
                    "schema_version",
                    "Input schema_version does not match the configuration document.",
                )
            ],
        )
    if version.sequence != simulation_input.version_sequence:
        return _invalid_context_result(
            simulation_input,
            [
                _error(
                    "context.version_sequence_mismatch",
                    "version_sequence",
                    "Input version_sequence does not match the persisted workflow version.",
                )
            ],
        )
    if version.configuration != simulation_input.configuration:
        return _invalid_context_result(
            simulation_input,
            [
                _error(
                    "context.configuration_mismatch",
                    "configuration",
                    "Input configuration does not match the persisted workflow version snapshot.",
                )
            ],
        )
    if version.schema_version != simulation_input.schema_version:
        return _invalid_context_result(
            simulation_input,
            [
                _error(
                    "context.schema_version_mismatch",
                    "schema_version",
                    "Input schema_version does not match the persisted schema version.",
                )
            ],
        )

    return _evaluate(simulation_input)


def _evaluate(simulation_input: SimulationInput) -> SimulationResult:
    stages: list[StageResult] = []
    warnings: list[SimulationIssue] = []
    errors: list[SimulationIssue] = []
    route_outcome = ROUTE_APPROVED
    rejection: Mapping[str, Any] | None = None
    blocked = False
    transaction_values = _transaction_values(simulation_input.transaction)
    group_ids = {
        group["id"]
        for stage in simulation_input.configuration["stages"]
        for group in stage["approval_groups"]
    }
    stage_ids = {stage["id"] for stage in simulation_input.configuration["stages"]}
    for group_id in sorted(simulation_input.decisions, key=str):
        if group_id not in group_ids:
            warnings.append(
                _warning(
                    "decision.unknown_group",
                    f"decisions.{group_id}",
                    "The decision references an approval group that is not in the configuration.",
                )
            )
    for stage_id in sorted(simulation_input.resubmission_attempts, key=str):
        if stage_id not in stage_ids:
            warnings.append(
                _warning(
                    "resubmission.unknown_stage",
                    f"resubmission_attempts.{stage_id}",
                    "The resubmission attempt count references a stage that is not in the "
                    "configuration.",
                )
            )

    for index, stage_config in enumerate(simulation_input.configuration["stages"]):
        stage_path = f"stages[{index}]"
        stage_result, control, stage_issues = _evaluate_stage(
            simulation_input,
            stage_config,
            index,
            stage_path,
            transaction_values,
        )
        stages.append(stage_result)
        stage_issues = list(stage_issues)
        for group in stage_result.groups:
            stage_issues.extend(group.issues)
        warnings.extend(issue for issue in stage_issues if issue.severity == "warning")
        errors.extend(issue for issue in stage_issues if issue.severity == "error")

        if control == "rejected":
            route_outcome = ROUTE_REJECTED
            rejection = _rejection_payload(
                stage_config, stage_result, outcome="rejected"
            )
            break
        if control == "returned":
            rejection = _return_payload(simulation_input, stage_config, stage_result)
            if rejection["outcome"] == "resubmission_exhausted":
                route_outcome = ROUTE_REJECTED
                warnings.append(
                    _warning(
                        "resubmission.exhausted",
                        f"stages[{index}].resubmission.max_attempts",
                        "The resubmission attempt limit has been reached.",
                    )
                )
            else:
                route_outcome = ROUTE_RETURNED
                if rejection.get("require_comment"):
                    warnings.append(
                        _warning(
                            "resubmission.comment_required",
                            f"stages[{index}].resubmission.require_comment",
                            "Resubmission requires a comment.",
                        )
                    )
            break
        if control in ("blocked", "incomplete"):
            route_outcome = ROUTE_INCOMPLETE
            blocked = control == "blocked"
            break

    if errors or blocked:
        status = STATUS_BLOCKED
    else:
        status = STATUS_COMPLETED

    return SimulationResult(
        status=status,
        route_outcome=route_outcome,
        schema_version=simulation_input.schema_version,
        definition_id=simulation_input.definition_id,
        version_id=simulation_input.version_id,
        version_sequence=simulation_input.version_sequence,
        as_of=simulation_input.as_of,
        stages=tuple(stages),
        rejection=rejection,
        warnings=tuple(warnings),
        errors=tuple(errors),
    )


def _evaluate_stage(
    simulation_input: SimulationInput,
    stage_config: Mapping[str, Any],
    index: int,
    path: str,
    transaction_values: Mapping[str, Any],
) -> tuple[StageResult, str, tuple[SimulationIssue, ...]]:
    stage_issues: list[SimulationIssue] = []
    condition_result = None
    if "condition" in stage_config:
        condition_result = _evaluate_condition(
            stage_config["condition"], transaction_values, f"{path}.condition"
        )
        if condition_result.status == CONDITION_INSUFFICIENT:
            stage_issues.append(
                _error(
                    "condition.insufficient_context",
                    f"{path}.condition",
                    condition_result.message or "A condition operand is missing.",
                )
            )
            return (
                _stage_result(
                    stage_config,
                    index,
                    STAGE_BLOCKED,
                    condition_result,
                    (),
                    None,
                    stage_issues,
                ),
                "blocked",
                tuple(stage_issues),
            )
        if condition_result.status == CONDITION_INVALID:
            stage_issues.append(
                _error(
                    "condition.invalid",
                    f"{path}.condition",
                    condition_result.message or "A condition value is invalid.",
                )
            )
            return (
                _stage_result(
                    stage_config,
                    index,
                    STAGE_BLOCKED,
                    condition_result,
                    (),
                    None,
                    stage_issues,
                ),
                "blocked",
                tuple(stage_issues),
            )
        if condition_result.status == CONDITION_NOT_MATCHED:
            return (
                _stage_result(
                    stage_config,
                    index,
                    STAGE_SKIPPED,
                    condition_result,
                    (),
                    None,
                    stage_issues,
                ),
                "continue",
                tuple(stage_issues),
            )

    groups: list[GroupResult] = []
    for group_index, group_config in enumerate(stage_config["approval_groups"]):
        group_path = f"{path}.approval_groups[{group_index}]"
        groups.append(
            _evaluate_group(
                simulation_input,
                group_config,
                group_path,
                transaction_values,
            )
        )

    non_skipped = tuple(group for group in groups if group.status != GROUP_SKIPPED)
    if not non_skipped:
        return (
            _stage_result(
                stage_config,
                index,
                STAGE_SKIPPED,
                condition_result,
                tuple(groups),
                None,
                stage_issues,
            ),
            "continue",
            tuple(stage_issues),
        )

    if any(group.status == GROUP_BLOCKED for group in non_skipped):
        return (
            _stage_result(
                stage_config,
                index,
                STAGE_BLOCKED,
                condition_result,
                tuple(groups),
                None,
                stage_issues,
            ),
            "blocked",
            tuple(stage_issues),
        )

    approved_groups = sum(1 for group in non_skipped if group.status == GROUP_APPROVED)
    rejected_groups = sum(1 for group in non_skipped if group.status == GROUP_REJECTED)
    pending_groups = sum(
        1 for group in non_skipped if group.status == GROUP_QUORUM_NOT_MET
    )
    group_quorum = _stage_quorum(
        stage_config.get("group_quorum"),
        eligible=len(non_skipped),
        approved=approved_groups,
        rejected=rejected_groups,
        abstained=pending_groups,
    )
    if group_quorum.required > group_quorum.eligible:
        stage_issues.append(
            _warning(
                "quorum.exceeds_eligible",
                f"{path}.group_quorum",
                "The stage group quorum requires more groups than were eligible.",
            )
        )
    if rejected_groups:
        stage_status = STAGE_REJECTED
        control = (
            "returned"
            if stage_config.get("on_reject") == "return_for_correction"
            else "rejected"
        )
    elif approved_groups >= group_quorum.required:
        stage_status = STAGE_APPROVED
        control = "continue"
    else:
        stage_status = STAGE_QUORUM_NOT_MET
        control = "incomplete"

    return (
        _stage_result(
            stage_config,
            index,
            stage_status,
            condition_result,
            tuple(groups),
            group_quorum,
            stage_issues,
        ),
        control,
        tuple(stage_issues),
    )


def _evaluate_group(
    simulation_input: SimulationInput,
    group_config: Mapping[str, Any],
    path: str,
    transaction_values: Mapping[str, Any],
) -> GroupResult:
    issues: list[SimulationIssue] = []
    condition_result = None
    if "condition" in group_config:
        condition_result = _evaluate_condition(
            group_config["condition"], transaction_values, f"{path}.condition"
        )
        if condition_result.status == CONDITION_INSUFFICIENT:
            issues.append(
                _error(
                    "condition.insufficient_context",
                    f"{path}.condition",
                    condition_result.message or "A condition operand is missing.",
                )
            )
            return _group_result(
                group_config, GROUP_BLOCKED, condition_result, None, None, issues
            )
        if condition_result.status == CONDITION_INVALID:
            issues.append(
                _error(
                    "condition.invalid",
                    f"{path}.condition",
                    condition_result.message or "A condition value is invalid.",
                )
            )
            return _group_result(
                group_config, GROUP_BLOCKED, condition_result, None, None, issues
            )
        if condition_result.status == CONDITION_NOT_MATCHED:
            return _group_result(
                group_config, GROUP_SKIPPED, condition_result, None, None, issues
            )

    resolver = group_config["resolver"]
    resolver_outcome = resolve_group_resolver(
        resolver=resolver,
        tenant_id=simulation_input.tenant_id,
        organization_id=simulation_input.organization_id,
        transaction_unit_id=simulation_input.transaction.unit_id,
        requester_user_id=simulation_input.requester.user_id,
        as_of=simulation_input.as_of,
    )
    if resolver_outcome.status != "resolved":
        issues.append(
            _resolver_issue(resolver_outcome.status, f"{path}.resolver")
        )
        return _group_result(
            group_config,
            GROUP_BLOCKED,
            condition_result,
            resolver_outcome,
            None,
            issues,
        )
    if not resolver_outcome.approvers:
        issues.append(
            _warning(
                "resolver.no_match",
                f"{path}.resolver",
                "The resolver returned no approvers.",
            )
        )
        return _group_result(
            group_config,
            GROUP_BLOCKED,
            condition_result,
            resolver_outcome,
            None,
            issues,
        )

    decision_counts, decision_issues, decisions_blocked = _decision_counts(
        simulation_input.decisions.get(group_config["id"], {}),
        resolver_outcome,
        f"{path}.decisions",
    )
    issues.extend(decision_issues)
    if decisions_blocked:
        return _group_result(
            group_config,
            GROUP_BLOCKED,
            condition_result,
            resolver_outcome,
            None,
            issues,
        )

    quorum = _group_quorum(group_config["quorum"], decision_counts, path)
    if quorum.required > quorum.eligible:
        issues.append(
            _warning(
                "quorum.exceeds_eligible",
                f"{path}.quorum",
                "The configured quorum requires more approvers than were resolved.",
            )
        )
    if quorum.status == "met":
        group_status = GROUP_APPROVED
    elif decision_counts[DECISION_REJECT]:
        group_status = GROUP_REJECTED
    else:
        group_status = GROUP_QUORUM_NOT_MET
    return _group_result(
        group_config,
        group_status,
        condition_result,
        resolver_outcome,
        quorum,
        issues,
        decision_counts,
    )


def _group_result(
    group_config: Mapping[str, Any],
    status: str,
    condition: ConditionResult | None,
    resolver_outcome: ResolverResult | None,
    quorum: QuorumResult | None,
    issues: list[SimulationIssue],
    decision_counts: Mapping[str, int] | None = None,
) -> GroupResult:
    return GroupResult(
        id=group_config["id"],
        name=group_config.get("name"),
        status=status,
        condition=condition,
        resolver=group_config["resolver"],
        resolver_outcome=resolver_outcome
        or ResolverResult(
            status=NOT_EVALUATED,
            detail="Resolver was not evaluated because the group was skipped or blocked.",
        ),
        quorum=quorum,
        decision_counts=decision_counts
        or {
            DECISION_APPROVE: 0,
            DECISION_REJECT: 0,
            DECISION_ABSTAIN: 0,
            "explicit": 0,
            "defaulted": 0,
        },
        issues=tuple(issues),
    )


def _stage_result(
    stage_config: Mapping[str, Any],
    index: int,
    status: str,
    condition: ConditionResult | None,
    groups: tuple[GroupResult, ...],
    group_quorum: QuorumResult | None,
    issues: list[SimulationIssue],
) -> StageResult:
    return StageResult(
        id=stage_config["id"],
        name=stage_config["name"],
        order=index + 1,
        status=status,
        condition=condition,
        groups=groups,
        group_quorum=group_quorum,
        on_reject=stage_config["on_reject"],
        return_to_stage_id=stage_config.get("return_to_stage_id"),
        resubmission=stage_config.get("resubmission"),
        sla=stage_config.get("sla"),
        policy=stage_config.get("policy"),
        issues=tuple(issues),
    )


def _group_quorum(
    quorum_config: Mapping[str, Any],
    decision_counts: Mapping[str, int],
    path: str,
) -> QuorumResult:
    eligible = (
        decision_counts[DECISION_APPROVE]
        + decision_counts[DECISION_REJECT]
        + decision_counts[DECISION_ABSTAIN]
    )
    required = _required_quorum(quorum_config, eligible)
    status = "met" if decision_counts[DECISION_APPROVE] >= required else "not_met"
    return QuorumResult(
        type=quorum_config["type"],
        required=required,
        eligible=eligible,
        approved=decision_counts[DECISION_APPROVE],
        rejected=decision_counts[DECISION_REJECT],
        abstained=decision_counts[DECISION_ABSTAIN],
        status=status,
    )


def _stage_quorum(
    quorum_config: Mapping[str, Any] | None,
    *,
    eligible: int,
    approved: int,
    rejected: int,
    abstained: int,
) -> QuorumResult:
    if quorum_config is None:
        required = 1
        quorum_type = "any"
    else:
        required = _required_quorum(quorum_config, eligible)
        quorum_type = quorum_config["type"]
    status = "met" if approved >= required else "not_met"
    return QuorumResult(
        type=quorum_type,
        required=required,
        eligible=eligible,
        approved=approved,
        rejected=rejected,
        abstained=abstained,
        status=status,
    )


def _required_quorum(quorum_config: Mapping[str, Any], eligible: int) -> int:
    quorum_type = quorum_config["type"]
    if quorum_type == "any":
        return 1
    if quorum_type == "all":
        return eligible
    if quorum_type == "count":
        return quorum_config["count"]
    return math.ceil(eligible * quorum_config["percentage"] / 100)


def _decision_counts(
    decisions: Mapping[str, str],
    resolver_outcome: ResolverResult,
    path: str,
) -> tuple[dict[str, int], list[SimulationIssue], bool]:
    counts = {
        DECISION_APPROVE: 0,
        DECISION_REJECT: 0,
        DECISION_ABSTAIN: 0,
        "explicit": 0,
        "defaulted": 0,
    }
    issues: list[SimulationIssue] = []
    if not isinstance(decisions, Mapping):
        issues.append(
            _error(
                "decision.invalid",
                path,
                "Approval decisions must be a mapping of approver IDs to decisions.",
            )
        )
        return counts, issues, True

    approver_ids = {str(approver.user_id) for approver in resolver_outcome.approvers}
    mentioned: set[str] = set()
    blocked = False
    for raw_approver_id in sorted(decisions, key=str):
        decision = decisions[raw_approver_id]
        try:
            approver_id = str(UUID(str(raw_approver_id)))
        except (ValueError, TypeError, AttributeError):
            approver_id = str(raw_approver_id)
        if approver_id not in approver_ids:
            issues.append(
                _warning(
                    "decision.unknown_approver",
                    f"{path}.{approver_id}",
                    "The decision references an approver that the resolver did not return.",
                )
            )
            continue
        if approver_id in mentioned:
            issues.append(
                _warning(
                    "decision.duplicate",
                    f"{path}.{approver_id}",
                    "More than one decision key maps to the same approver.",
                )
            )
            continue
        mentioned.add(approver_id)
        if not isinstance(decision, str) or decision not in DECISION_VALUES:
            issues.append(
                _error(
                    "decision.invalid",
                    f"{path}.{approver_id}",
                    "Decision must be 'approve', 'reject' or 'abstain'.",
                )
            )
            blocked = True
            continue
        counts[decision] += 1
        counts["explicit"] += 1

    # Simulation defaults unmentioned resolved approvers to approve. This is a
    # synthetic decision, reported separately from explicit decisions.
    defaulted = len(approver_ids - mentioned)
    counts[DECISION_APPROVE] += defaulted
    counts["defaulted"] = defaulted
    return counts, issues, blocked


def _evaluate_condition(
    condition: Mapping[str, Any],
    transaction_values: Mapping[str, Any],
    path: str,
) -> ConditionResult:
    if "all" in condition or "any" in condition:
        combinator = "all" if "all" in condition else "any"
        branches = tuple(
            _evaluate_condition(branch, transaction_values, f"{path}.{combinator}[{index}]")
            for index, branch in enumerate(condition[combinator])
        )
        statuses = {branch.status for branch in branches}
        if combinator == "all":
            if CONDITION_NOT_MATCHED in statuses:
                status = CONDITION_NOT_MATCHED
            elif CONDITION_INVALID in statuses:
                status = CONDITION_INVALID
            elif CONDITION_INSUFFICIENT in statuses:
                status = CONDITION_INSUFFICIENT
            else:
                status = CONDITION_MATCHED
        else:
            if CONDITION_MATCHED in statuses:
                status = CONDITION_MATCHED
            elif CONDITION_INVALID in statuses:
                status = CONDITION_INVALID
            elif CONDITION_INSUFFICIENT in statuses:
                status = CONDITION_INSUFFICIENT
            else:
                status = CONDITION_NOT_MATCHED
        return ConditionResult(
            status=status,
            path=path,
            branches=branches,
        )

    operand = condition["operand"]
    operator = condition["operator"]
    expected = condition["value"]
    if operand not in transaction_values or transaction_values[operand] is None:
        return ConditionResult(
            status=CONDITION_INSUFFICIENT,
            path=path,
            operand=operand,
            operator=operator,
            value=expected,
            message=f"The transaction context does not supply {operand}.",
        )
    actual = transaction_values[operand]

    if operand == "transaction.amount":
        actual_decimal = _to_decimal(actual)
        expected_decimal = _to_decimal(expected)
        if actual_decimal is None or expected_decimal is None:
            return ConditionResult(
                status=CONDITION_INVALID,
                path=path,
                operand=operand,
                operator=operator,
                value=expected,
                message="Amount comparison requires finite numeric values.",
            )
        result = _compare_numeric(actual_decimal, operator, expected_decimal)
    else:
        if not isinstance(actual, str):
            return ConditionResult(
                status=CONDITION_INVALID,
                path=path,
                operand=operand,
                operator=operator,
                value=expected,
                message=f"The transaction value for {operand} must be a string.",
            )
        result = _compare_code(actual, operator, expected)
        if result is None:
            return ConditionResult(
                status=CONDITION_INVALID,
                path=path,
                operand=operand,
                operator=operator,
                value=expected,
                message=f"The operator {operator!r} is not valid for {operand}.",
            )
    return ConditionResult(
        status=CONDITION_MATCHED if result else CONDITION_NOT_MATCHED,
        path=path,
        operand=operand,
        operator=operator,
        value=expected,
    )


def _compare_numeric(actual: Decimal, operator: str, expected: Decimal) -> bool:
    if operator == "eq":
        return actual == expected
    if operator == "neq":
        return actual != expected
    if operator == "lt":
        return actual < expected
    if operator == "lte":
        return actual <= expected
    if operator == "gt":
        return actual > expected
    if operator == "gte":
        return actual >= expected
    return False


def _compare_code(actual: str, operator: str, expected: Any) -> bool | None:
    if operator == "eq":
        return isinstance(expected, str) and actual == expected
    if operator == "neq":
        return isinstance(expected, str) and actual != expected
    if operator == "in":
        return isinstance(expected, list) and actual in expected
    if operator == "not_in":
        return isinstance(expected, list) and actual not in expected
    return None


def _return_payload(
    simulation_input: SimulationInput,
    stage_config: Mapping[str, Any],
    stage_result: StageResult,
) -> Mapping[str, Any]:
    stage_id = stage_config["id"]
    resubmission = stage_config.get("resubmission") or {}
    attempts = simulation_input.resubmission_attempts.get(stage_id, 0)
    max_attempts = resubmission.get("max_attempts")
    payload = _rejection_payload(stage_config, stage_result, outcome="returned")
    payload = dict(payload)
    payload.update(
        {
            "return_to_stage_id": stage_config.get("return_to_stage_id"),
            "attempts_used": attempts,
            "max_attempts": max_attempts,
            "remaining_attempts": (
                max(0, max_attempts - attempts) if isinstance(max_attempts, int) else None
            ),
            "require_comment": bool(resubmission.get("require_comment", False)),
        }
    )
    if isinstance(max_attempts, int) and attempts >= max_attempts:
        payload["outcome"] = "resubmission_exhausted"
    elif stage_config.get("return_to_stage_id"):
        payload["outcome"] = "returned_to_stage"
    else:
        payload["outcome"] = "returned_to_requester"
    return payload


def _rejection_payload(
    stage_config: Mapping[str, Any],
    stage_result: StageResult,
    *,
    outcome: str,
) -> Mapping[str, Any]:
    return {
        "stage_id": stage_config["id"],
        "stage_status": stage_result.status,
        "on_reject": stage_config["on_reject"],
        "return_to_stage_id": stage_config.get("return_to_stage_id"),
        "outcome": outcome,
    }


def _resolver_issue(status: str, path: str) -> SimulationIssue:
    if status == NO_MATCH:
        return _warning(
            "resolver.no_match",
            path,
            "The resolver found no approver for the supplied context.",
        )
    if status == AMBIGUOUS:
        return _warning(
            "resolver.ambiguous",
            path,
            "The resolver found more than one possible approver; no person was chosen.",
        )
    if status == INSUFFICIENT_CONTEXT:
        return _error(
            "resolver.insufficient_context",
            path,
            "The resolver requires context that the simulation input did not supply.",
        )
    if status == UNSUPPORTED:
        return _error(
            "resolver.unsupported",
            path,
            "The configured resolver type is not supported.",
        )
    if status == INVALID:
        return _error(
            "resolver.invalid",
            path,
            "The resolver definition is invalid or malformed.",
        )
    return _error(
        "resolver.unresolved",
        path,
        "The resolver did not return a usable outcome.",
    )


def _validate_scalar_context(simulation_input: SimulationInput) -> list[SimulationIssue]:
    issues: list[SimulationIssue] = []
    if not isinstance(simulation_input.schema_version, int) or isinstance(
        simulation_input.schema_version, bool
    ):
        issues.append(
            _error(
                "context.schema_version_invalid",
                "schema_version",
                "schema_version must be an integer.",
            )
        )
    if not isinstance(simulation_input.version_sequence, int) or isinstance(
        simulation_input.version_sequence, bool
    ):
        issues.append(
            _error(
                "context.version_sequence_invalid",
                "version_sequence",
                "version_sequence must be an integer.",
            )
        )
    for field_name in ("tenant_id", "organization_id", "definition_id", "version_id"):
        if not isinstance(getattr(simulation_input, field_name), UUID):
            issues.append(
                _error(
                    f"context.{field_name}_invalid",
                    field_name,
                    f"{field_name} must be a UUID.",
                )
            )
    if not isinstance(simulation_input.as_of, datetime):
        issues.append(
            _error("context.as_of_invalid", "as_of", "as_of must be a datetime.")
        )
    elif simulation_input.as_of.tzinfo is None or simulation_input.as_of.utcoffset() is None:
        issues.append(
            _error(
                "context.as_of_invalid",
                "as_of",
                "as_of must be timezone-aware so the result is deterministic.",
            )
        )

    transaction = simulation_input.transaction
    if not isinstance(transaction, TransactionContext):
        issues.append(
            _error(
                "context.transaction_invalid",
                "transaction",
                "transaction must be a TransactionContext.",
            )
        )
    else:
        if transaction.amount is not None and (
            not isinstance(transaction.amount, (Decimal, int, float))
            or _to_decimal(transaction.amount) is None
        ):
            issues.append(
                _error(
                    "context.amount_invalid",
                    "transaction.amount",
                    "transaction.amount must be a finite number.",
                )
            )
        for field_name in ("category", "project", "site", "department", "cost_centre"):
            value = getattr(transaction, field_name)
            if value is not None and not isinstance(value, str):
                issues.append(
                    _error(
                        "context.value_invalid",
                        f"transaction.{field_name}",
                        f"transaction.{field_name} must be a string.",
                    )
                )
        if transaction.unit_id is not None and not isinstance(transaction.unit_id, UUID):
            issues.append(
                _error(
                    "context.unit_id_invalid",
                    "transaction.unit_id",
                    "transaction.unit_id must be a UUID.",
                )
            )

    requester = simulation_input.requester
    if not isinstance(requester, RequesterContext):
        issues.append(
            _error(
                "context.requester_invalid",
                "requester",
                "requester must be a RequesterContext.",
            )
        )
    elif not isinstance(requester.user_id, UUID):
        issues.append(
            _error(
                "context.requester_invalid",
                "requester.user_id",
                "requester.user_id must be a UUID.",
            )
        )

    if not isinstance(simulation_input.decisions, Mapping):
        issues.append(
            _error(
                "decision.invalid",
                "decisions",
                "decisions must be a mapping of group IDs to approver decisions.",
            )
        )
    else:
        for group_id in sorted(simulation_input.decisions, key=str):
            group_decisions = simulation_input.decisions[group_id]
            if not isinstance(group_id, str) or not isinstance(group_decisions, Mapping):
                issues.append(
                    _error(
                        "decision.invalid",
                        f"decisions.{group_id}",
                        "Each group decision must be a mapping of approver IDs to decisions.",
                    )
                )
                continue
            for approver_id in sorted(group_decisions, key=str):
                decision = group_decisions[approver_id]
                if not isinstance(approver_id, str):
                    issues.append(
                        _error(
                            "decision.invalid",
                            f"decisions.{group_id}.{approver_id}",
                            "Approver IDs must be strings.",
                        )
                    )
                    continue
                if not isinstance(decision, str) or decision not in DECISION_VALUES:
                    issues.append(
                        _error(
                            "decision.invalid",
                            f"decisions.{group_id}.{approver_id}",
                            "Decision must be 'approve', 'reject' or 'abstain'.",
                        )
                    )

    if not isinstance(simulation_input.resubmission_attempts, Mapping):
        issues.append(
            _error(
                "resubmission.attempts_invalid",
                "resubmission_attempts",
                "resubmission_attempts must be a mapping of stage IDs to attempt counts.",
            )
        )
    else:
        for stage_id in sorted(simulation_input.resubmission_attempts, key=str):
            attempts = simulation_input.resubmission_attempts[stage_id]
            if (
                not isinstance(stage_id, str)
                or not isinstance(attempts, int)
                or isinstance(attempts, bool)
                or attempts < 0
            ):
                issues.append(
                    _error(
                        "resubmission.attempts_invalid",
                        f"resubmission_attempts.{stage_id}",
                        "Attempt counts must be non-negative integers.",
                    )
                )
    return issues


def _load_persisted_context(
    simulation_input: SimulationInput,
) -> tuple[list[SimulationIssue], WorkflowDefinition | None, WorkflowVersion | None]:
    issues: list[SimulationIssue] = []
    organization = Organization.objects.filter(
        id=simulation_input.organization_id,
        tenant_id=simulation_input.tenant_id,
    ).first()
    if organization is None:
        return (
            [
                _error(
                    "context.organization_not_found",
                    "organization_id",
                    "The organization does not exist in the supplied tenant.",
                )
            ],
            None,
            None,
        )

    definition = WorkflowDefinition.objects.filter(
        id=simulation_input.definition_id,
        tenant_id=simulation_input.tenant_id,
        organization_id=simulation_input.organization_id,
    ).first()
    if definition is None:
        issues.append(
            _error(
                "context.definition_not_found",
                "definition_id",
                "The workflow definition does not exist in the supplied organization.",
            )
        )
    version = WorkflowVersion.objects.filter(
        id=simulation_input.version_id,
        tenant_id=simulation_input.tenant_id,
        organization_id=simulation_input.organization_id,
        definition_id=simulation_input.definition_id,
    ).first()
    if version is None:
        issues.append(
            _error(
                "context.version_not_found",
                "version_id",
                "The workflow version does not exist for the supplied definition and organization.",
            )
        )

    user = User.objects.filter(
        id=simulation_input.requester.user_id,
        is_active=True,
    ).first()
    if user is None:
        issues.append(
            _error(
                "context.requester_not_found",
                "requester.user_id",
                "The requester does not exist or is inactive.",
            )
        )
    else:
        if not TenantMembership.objects.filter(
            tenant_id=simulation_input.tenant_id,
            user_id=user.id,
            is_active=True,
        ).exists():
            issues.append(
                _error(
                    "context.requester_not_member",
                    "requester.user_id",
                    "The requester is not an active member of the tenant.",
                )
            )
        elif not OrganizationMembership.objects.filter(
            tenant_id=simulation_input.tenant_id,
            organization_id=simulation_input.organization_id,
            user_id=user.id,
            is_active=True,
        ).exists():
            issues.append(
                _error(
                    "context.requester_not_member",
                    "requester.user_id",
                    "The requester is not an active member of the organization.",
                )
            )
    return issues, definition, version


def _transaction_values(transaction: TransactionContext) -> dict[str, Any]:
    return {
        "transaction.amount": transaction.amount,
        "transaction.category": transaction.category,
        "transaction.project": transaction.project,
        "transaction.site": transaction.site,
        "transaction.department": transaction.department,
        "transaction.cost_centre": transaction.cost_centre,
    }


def _invalid_configuration_result(
    simulation_input: SimulationInput, issues: tuple[ValidationIssue, ...]
) -> SimulationResult:
    errors = tuple(
        SimulationIssue(
            code=issue.code,
            path=issue.path,
            message=issue.message,
            severity="error",
        )
        for issue in issues
    )
    return SimulationResult(
        status=STATUS_INVALID_CONFIGURATION,
        route_outcome=ROUTE_NOT_STARTED,
        schema_version=_safe_schema_version(simulation_input),
        definition_id=simulation_input.definition_id,
        version_id=simulation_input.version_id,
        version_sequence=simulation_input.version_sequence,
        as_of=simulation_input.as_of,
        errors=errors,
    )


def _invalid_context_result(
    simulation_input: SimulationInput, issues: list[SimulationIssue]
) -> SimulationResult:
    return SimulationResult(
        status=STATUS_INVALID_CONTEXT,
        route_outcome=ROUTE_NOT_STARTED,
        schema_version=_safe_schema_version(simulation_input),
        definition_id=simulation_input.definition_id,
        version_id=simulation_input.version_id,
        version_sequence=simulation_input.version_sequence,
        as_of=simulation_input.as_of,
        errors=tuple(issues),
    )


def _safe_schema_version(simulation_input: SimulationInput) -> int | None:
    value = simulation_input.schema_version
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _error(code: str, path: str, message: str) -> SimulationIssue:
    return SimulationIssue(code=code, path=path, message=message, severity="error")


def _warning(code: str, path: str, message: str) -> SimulationIssue:
    return SimulationIssue(code=code, path=path, message=message, severity="warning")


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        decimal = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not decimal.is_finite():
        return None
    return decimal


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value
