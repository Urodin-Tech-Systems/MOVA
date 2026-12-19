# D4 — Scope and implementation decisions

**Recorded:** 19 December 2026
**Applies to:** Increment 1.2-D4 — Workflow Definitions
**Current position:** D4.0 discovery and design complete; D4.1 not started.

This document records the constraints that shape D4 implementation. Read it with Architecture v2.1, the accepted ADRs and the D4 workflow-definition plan.

## 1. Permissions and governance

- Add only workflow.definition.read and workflow.definition.manage through the existing permission registry and migration conventions.
- Do not change authorization evaluator semantics, permission inheritance, security boundaries or delegation behaviour.
- Extend the existing GovernanceChange framework for workflow publish and activate changes. Do not create a parallel governance framework.
- Publish and activate through the existing Tier-2 maker-checker controls. Maker and checker must differ. Require a reason, impact preview, effective date and optimistic concurrency.
- Draft retirement and active withdrawal remain direct-authorised, audited Tier-1 safety actions under ADR-034.

## 2. Resolver support

- Support unit_manager, including ancestor fallback only where the existing service supports it.
- Support requester_manager through the existing ReportingLine.
- Support role_holder for non-monetary roles only.
- Support functional_lead only where the existing assignment/role services provide it.
- Reject authority_holder and budget_holder until ADR-031 ApprovalAuthority is implemented.
- Do not substitute another resolver or simulate monetary authority.
- Keep configuration validity separate from runtime resolver availability. A vacant or unresolved approver is a simulation result, not automatically a schema error.

## 3. Effective dates

- An immediately effective activation is applied synchronously through the existing checker-approval flow.
- A future-effective activation remains approved but unapplied until explicitly applied after its effective time.
- Do not add a scheduler, timer or worker for future activation.

## 4. Withdrawal and restoration

- Withdrawal clears the active designation and permanently retires that version.
- A withdrawn/retired version cannot be reactivated.
- Restoration requires a new version, which may copy the prior configuration, followed by normal publication and activation.

## 5. Guard operands and simulation

- Future-domain guards use typed, namespaced stable-code operands.
- Simulation receives synthetic values for those operands.
- Do not add premature foreign-key dependencies on domain catalogues or modules.
- Validation and simulation remain deterministic and side-effect-free.
- Simulation must not create tasks, notifications, audit/outbox events, real approver assignments or business effects.

## 6. Worktree and integration

- D4 base: main/origin/main at d6025ea22a4fda225f54378fda929e10e6995a5f.
- D4 worktree: C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions.
- D4 branch: feat/1.2-d4-workflow-definitions.
- Preserve the separate D3.6b checkout and all its uncommitted entries unchanged.
- Use D4-IMPLEMENTATION-MAP.md as the integration map.
- Report any newly discovered issue that would cross an accepted architecture or security boundary before changing that boundary.
- Do not commit, push, create a PR, merge, release, deploy or perform production/provider operations without separate approval.
