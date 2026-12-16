> **RECONCILIATION (Architecture v2.1, 2026-12-13) - READ FIRST.**
> This discovery proposal was reconciled into the authoritative architecture
> by the v2.1 documentation consolidation. Status is now **ACCEPTED AS
> AMENDED** - it is retained as the research record, not a competing authority.
> Decisions: ADR-028 (structure/relationships), ADR-029 (scopes/inheritance/RLS),
> ADR-030 (delegation redesign + API prohibition), ADR-031 (approval authority),
> ADR-032 (workflow definitions/snapshots), ADR-033 (**CTE over closure table**
> for D1, with revisit trigger - resolving Section 20.1's open choice),
> ADR-034 (config tiers; supersedes ADR-025 intent). Authoritative text:
> `MOVA_Enterprise_System_Architecture_v2.1.md` Sections 6-10.
>
> **Corrections/amendments to this proposal (v2.1 prevails on conflict):**
> 1. Section 4.2/14: `project` as a unit type is an interim scoping bridge only.
>    Projects & Grants is a first-class domain (ADR-036); project structures
>    must not duplicate the organisation hierarchy.
> 2. Section 4.1 `UnitClosure`: not built in D1 (ADR-033); traversal is
>    recursive CTE over effective-dated placements. Closure is a possible
>    derived read model under the ADR-033 revisit trigger only.
> 3. Project scopes (Section 19 "later") now resolve to the Projects domain's
>    typed scope, not unit types, when that domain lands.
> 4. Open questions Q1-Q8 are **resolved** in ADR-028 (Q1 seeded-first, Q2 no
>    co-primary managers, Q8 routing-only), ADR-029 (RLS deferral), ADR-030
>    (Q3 Tier-2 for monetary/sensitive, Q6 ~90-day default cap), ADR-031
>    (Q4 personal-only v1, Q5 block/escalate on currency mismatch). Q7
>    (persist sensitive/delegated decisions always; routine reads not) is
>    adopted in Architecture v2.1 Section 10.
> 5. Nothing in Sections 4-19 was implemented by the v2.1 documentation task;
>    current-state claims remain those verified in Section 2 at `8dea00c`.
>    Next implementation: Increment 1.2-D1 (Roadmap), planned in the D1
>    hand-off accompanying the v2.1 PR - not started there.
>
> Below this header the original proposal text is preserved unedited for
> provenance, except the status line immediately following, which v2.1
> supersedes as recorded above.
# Organisational Authority and Workflow Model — Discovery Proposal

**Status:** ACCEPTED AS AMENDED by Architecture v2.1 (2026-12-13) via ADR-028..ADR-034 - see reconciliation header above. **Not implemented.**
Nothing in this document describes existing functionality unless a section
explicitly says "exists today" with a code reference. Conceptual models
below are design proposals for approval; several require new ADRs
(Section 20) before any BUILD work.

**Baseline verified at time of writing:** `origin/main` =
`8dea00c1b459a2c29adbf7e01e6795c427a19e80` (PR #14). Authority:
`docs/architecture/MOVA_Enterprise_System_Architecture_v2.0.md`
(Sections 3.4, 4, 5, 6, 7, 18, 27) and `docs/decisions/ADR-REGISTER.md`.

**Mode:** PLAN / research only. No application code, models, migrations,
APIs, permissions or configuration were changed to produce this document.

---

## 1. Executive recommendation

MOVA should **evolve — not replace — its existing Increment 1.1
authorization core** into a layered model that separates structure,
assignment, permission, scope, delegation, approval authority and
workflow execution. The existing core (permission catalogue in code,
tenant/organization `Role` bundles, effective-dated `RoleAssignment`,
`AccessScope`, `Delegation`, per-request server-side evaluation with a
reason-coded decision) is fundamentally sound and already matches
Architecture v2.0 Section 6. It lacks only the organisational layer beneath it:
units, unit assignments, unit-scoped authority, constrained delegation,
approval authority and configurable workflows.

Everything below is expressed as seven capabilities (A–H in Section 14), each
with a single owner, communicating through application services and
domain events per Architecture Section 4.2. No mega-model.

### The recommendation in one page

| # | Decision proposed | Rationale in one line |
|---|---|---|
| R1 | **One structural containment tree per organization** of typed `OrganizationalUnit`s, plus **separate typed relationships** for reporting, functional responsibility and operational ownership. | Containment (closure/roll-up) is genuinely hierarchical; reporting and matrix work are not — forcing them into one tree corrupts both. |
| R2 | Unit **types are organization-extensible data** seeded from a platform catalogue and carrying capability flags, not code enums per customer. | NGOs, companies and matrix organisations name structures differently; behaviour must key off capabilities, never off a type label. |
| R3 | `Site` and warehouse remain **domain records linked to a home unit**, not duplicated as units. Projects/cost centres remain their own dimensions. | Sites carry operational master data (address, warehouse stock); units carry structure. One link, two owners. |
| R4 | People join units through **effective-dated `UnitAssignment`s** (member, manager, deputy/acting, functional lead) independent of org membership and of roles. Many assignments per user, concurrently. | Membership, management, function and authority are different facts about a person; conflating them is the root defect in most hard-coded RBAC. |
| R5 | **Roles stay permission bundles** over the platform-owned, code-seeded action catalogue. System roles become templates; customer roles are data. No customer-invented backend permissions. | Preserves deny-by-default and the existing anti-privilege-escalation grant rule. |
| R6 | **Generalise `AccessScope` to units**, with per-permission descendant-inheritance policy (none / read / manage) declared in the code registry. Sensitive finance/HR permissions default to **no inheritance**. | Parent-scope access must never silently become unrestricted child access (Architecture Section 6). |
| R7 | **Approval authority is a separate governed assignment**, not a role and not a job title: holder, scope, transaction types/categories, decimal amount limit + currency, effective period, delegability. | "Manager" approves nothing by title; authority must be resolvable, capped and auditable. |
| R8 | **Delegation is subset-based and typed** (authority delegation vs acting appointment vs temporary grant vs task reassignment are distinct kinds), acceptance-aware, chain-proof by default, and capped by the delegator's own authority. The existing whole-assignment delegation semantics (see Section 2) must be superseded before any delegation API ships. | An acting manager must not inherit a whole role bundle. |
| R9 | **Workflows are versioned definitions with resolved-approver snapshots per transaction.** Draft, simulate/validate, maker-checker publish, active, retired. In-flight transactions keep their snapshot. | Configuration for customers without code change (ADR-009) without rewriting history (Architecture Sections 5.4, 7). |
| R10 | **Configuration governance in three tiers** (immediate audited edits / maker-checker publication / platform code-only), with reasons, impact preview and optimistic-concurrency control on every governed aggregate. | Administrators must not be able to silently remove financial controls or grant themselves unrestricted access. |
| R11 | Authorization stays **RBAC + scoped assignments + approval authority + SoD constraints**, with domain-service attribute checks where a record needs them. **A generic ABAC/XACML engine is explicitly deferred** (Section 3). | NIST hybrid practice: roles for coarse entitlement, attributes for record-level context; a policy engine now would be over-engineering. |
| R12 | Deliver incrementally: units+assignments, then unit scopes+role admin UI, then approval authority+constrained delegation, then workflow definitions (execution with first consuming domain). | Each step is independently valuable, testable and reversible; no big-bang redesign. |

**Simplest capable architecture, deliberately:** one containment tree +
typed side-relationships; one assignment concept reused with kinds;
one scope concept generalised; authority and workflow as separate
governed assignments/definitions. Anything more general (arbitrary
graph org charts, generic policy language, workflow *execution* before
a consuming domain exists) is deferred with reasons in Sections 19–20.

---

## 2. Current-state repository assessment

Verified by inspection of `main` @ `8dea00c`. "Exists" means code +
tests + CI evidence recorded in `IMPLEMENTATION_LOG.md`.

### 2.1 What exists and works

| Capability | Evidence | Notes |
|---|---|---|
| Tenant boundary, immutable `tenant_id`; org-scoped `organization_id`; PostgreSQL RLS (FORCE) as defence in depth; app-layer authorization primary | `platform_core/tenants/`, RLS migrations `tenants.0002/0003`, `tests/security/test_rls_isolation.py` (13 tests) | Transaction-scoped `set_config(..., is_local=true)` context (`tenants/context.py`) — pool-safe. |
| Server-resolved tenant/org context from active memberships only; malformed selectors fail closed; explicit org selector for non-safe methods | `tenants/middleware.py` | Natural extension point for unit context (Section 13). |
| Custom `User` (email identity), `TenantMembership`, `OrganizationMembership` (unique per user+tenant/org, `is_active`), `PlatformAdminAssignment` (effective-dated) | `identity/models.py` | Membership = gate, not authority — correct pattern to keep. |
| Platform-owned permission catalogue **defined in code**, seeded to DB by migrations; action-level codes with `requires_organization`, `is_platform`, `is_sensitive` flags | `authorization/registry.py`, `authorization/models.py:Permission`, migrations `0002/0004` | 17 permissions today. Domain modules add definitions; customers cannot invent codes. **Keep this ownership model.** |
| Tenant- or organization-defined `Role` bundles (`RolePermission`), `is_system` flag, `active/archived` status, unique code per tenant/org | `authorization/models.py:Role`, `api/roles.py` (list/create/update-permissions APIs exist) | Custom roles are already data, not code. System roles `owner`/`admin`/`member` are seeded templates — today `owner` and `admin` are identical (all tenant permissions), `member` is read-only codes. |
| Effective-dated `RoleAssignment` (membership×role×scope, active/revoked, reason, grantor), anti-escalation rule: actor must already hold every permission granted | `authorization/models.py:RoleAssignment`, `api/assignments.py`, `authorization/services.py:grantable_permission_codes` | Existing rule is the seed of config governance (Section 12). |
| `AccessScope` (tenant / organization / self, `include_descendants` flag) with DB check constraints and clean() tenant consistency | `authorization/models.py:AccessScope` | Only three scope kinds today; `include_descendants` is **not yet honoured** by evaluation (no descendants exist). |
| Per-request deny-by-default evaluation returning a reason-coded `AuthorizationDecision` (allowed?, reason, role codes, assignment IDs, matched scopes) | `authorization/services.py:evaluate_authorization`, `permissions.py:HasActionPermission` | Revocation/expiry take effect on next request (DB-evaluated per request) — a strength to preserve. |
| `Delegation` model: from a `RoleAssignment` to another membership, effective-dated, active/revoked; evaluated in `_tenant_grants` | `authorization/models.py:Delegation`, `services.py` delegation loop | **See warning in Section 9.1.** No delegation API endpoint exists today (not in `api/urls.py`) — evaluation-only, limiting current exposure. |
| `Organization` profile (Slice C): type catalogue, contact/address, country/currency/timezone/locale/fiscal month, validated, DB check constraints; `GET/PATCH /api/v1/organization/profile` behind `organization.read/update`; audit+outbox in one transaction, no-op writes nothing | `organizations/models.py`, `api/organization_profile.py` | Profile ≠ structure. Profile fields stay organization-level configuration under Section 5.2. |
| Minimal `Site` probe (name/code/status, org-scoped) with create/list API under `organization.site.*` permissions; frontend nav shell marks Sites/Roles/Audit "Planned" | `organizations/models.py:Site`, `api/sites.py`, `apps/web/components/app-shell.tsx` | Foundation probe only — the docstring says so explicitly. |
| Append-only `AuditEvent` (actor, action, target, before/after JSON, correlation, source) + transactional `OutboxEvent`; runtime DB role has no UPDATE/DELETE on audit | `audit/`, `events/` | Architecture Section 18 also requires **acting-as/delegation context** — not yet present (gap G7). |
| Frontend: same-origin proxy, session shell, context selectors from server payload only, permission-aware nav, `/organization` page | `apps/web/...` (Slices A–C, browser-verified in PR #14 closeout) | Frontend gating is presentation only — retained. |

### 2.2 Partially implemented / misleading seams

1. **Legacy membership `role` strings.** `TenantMembership.role` and
   `OrganizationMembership.role` (CharField, default `"member"`) coexist
   with `RoleAssignment`. Seed/bootstrap normalises them
   (`authorization/registry.py:normalize_legacy_role`, `bootstrap.py`).
   Two sources of truth for "what role is this person" is a latent
   defect: the string must be frozen as legacy display data and never
   read for authorization in new code.
2. **`include_descendants` exists but is inert.** Evaluation honours
   only exact tenant/org scope match (`services.py:_scope_allows`).
3. **`owner` equals `admin`.** Two system roles with identical bundles invite
   "owner is god" misuse; there is no break-glass distinction.
4. **Audit has no organization field** and no acting-as/delegation
   reference, although Section 18 requires acting context (gap G7).

### 2.3 Architecture-required but not supported (gaps)

| # | Gap | Architecture ref |
|---|---|---|
| G1 | No organizational units, hierarchy, departments, regions, districts, branches, cost centres, projects-as-structure | Sections 3.4, 5.2 |
| G2 | No user-to-unit assignments, management responsibility, multiple reporting lines, primary/secondary assignments | Sections 5.2, 6 |
| G3 | Scopes limited to tenant/org/self; no unit/site/project/warehouse/cost-centre scopes, no inheritance rules | Section 6 |
| G4 | Delegation grants the **entire source role bundle**; no subsetting, amount/category limits, acceptance workflow, kind distinction; no API | Section 6 |
| G5 | No approval-authority assignments (thresholds, transaction types, effective limits) | Section 6 |
| G6 | No workflow definitions, versions, simulation, dynamic approver resolution, snapshots — no workflow module exists | Section 7 |
| G7 | Audit lacks acting-as/delegation context and organization scoping | Section 18 |
| G8 | No configuration lifecycle (draft/publish/effective-date/maker-checker/impact preview) for roles, structures or thresholds — role edits today are immediate | Section 5.4 |
| G9 | No separation-of-duties rule engine (only grant-time anti-escalation exists) | Section 6 SoD |
| G10 | `Site` is a bare probe: no address, no unit link, no warehouse/cost-centre concepts, no hierarchy | Sections 5.2, 4.3 |

### 2.4 What must remain compatible

- `tenant_id` immutability, RLS posture, `mova_migrator`/`mova_app`
  split, and the FORCE-RLS migration discipline (incl. the
  `SET CONSTRAINTS ALL IMMEDIATE` lesson from Slice C).
- Permission codes already seeded (`organization.read/update`,
  `authorization.*`, `audit.read`, platform codes) and their
  `requires_organization` semantics — middleware pattern for
  non-safe methods included.
- `Role`/`RolePermission`/`RoleAssignment`/`AccessScope`/`Delegation`
  tables and APIs: evolve additively (nullable FKs, new scope kinds,
  new statuses), never destructively.
- `Organization` profile API/frontend; audit/outbox single-transaction
  pattern; session model (per-request evaluation).
- Existing identifiers: seeded system roles `owner/admin/member` must
  keep working for existing assignments.

---

## 3. Research sources and findings

Labels: **[ESTABLISHED]** = documented practice in the cited source.
**[MOVA]** = this proposal's recommendation applying it. Only
landing-page URLs verified reachable at research time are linked.

### 3.1 NIST SP 800-162 — Attribute Based Access Control (ABAC)

- Source: NIST SP 800-162, *Guide to Attribute Based Access Control
  (ABAC) Definition and Considerations* —
  https://csrc.nist.gov/publications/detail/sp/800-162/final
- **[ESTABLISHED]** ABAC decides from attributes of subject, object,
  environment and requested operation, governed by policy; it excels
  when access depends on record context (amount, owning unit, project)
  rather than static entitlement. NIST also warns ABAC policy
  administration and attribute governance are substantially more complex
  than RBAC, and attributes become a new trusted data supply chain.
- **[MOVA]** Adopt ABAC **selectively inside domain services** (a
  request's amount/unit/category are object attributes evaluated at the
  approval step), but do **not** build a generic policy-expression
  engine in Phase 1. Entitlement stays RBAC+scope (Section 11); approval
  authority and workflow conditions consume attributes through typed,
  testable rules. A generic engine is a named deferral (Section 19).

### 3.2 NIST RBAC model; SP 800-178; INCITS 359

- Sources: NIST SP 800-178 —
  https://csrc.nist.gov/publications/detail/sp/800-178/final ;
  ANSI/INCITS 359-2004 RBAC standard as summarised by NIST/CSRC RBAC
  pages (via https://csrc.nist.gov/projects/role-based-access-control).
- **[ESTABLISHED]** Core RBAC distinguishes permission *assignment to
  roles* from *user assignment to roles*, supports role hierarchies
  (senior roles inherit junior permissions), role sessions/activation,
  and constraints (static/dynamic separation of duty, cardinality).
  Administrative RBAC governs who may administer roles.
- **[MOVA]** Keep assignment-to-role separate from assignment-to-scope
  and from authority (three different verbs). **Reject role hierarchy
  inheritance of permission bundles** for MOVA v1: it recreates the
  "parent silently gets everything" failure and makes impact preview
  (Section 12) unreliable. Inheritance, where allowed, lives in *scope*
  (Section 7), per permission, explicitly. SoD becomes dynamic constraints
  evaluated at action time (Section 11), following the RBAC constraint model.

### 3.3 Delegated administration, eligible vs active assignment

- Source: Microsoft Entra Privileged Identity Management (PIM) —
  https://learn.microsoft.com/en-us/entra/id-governance/privileged-identity-management/pim-configure
- **[ESTABLISHED]** Enterprise pattern: separate *eligible* (may
  activate, time-bound, approval/justification on activation) from
  *active* (currently exercising) assignments; approvals gate
  activation of sensitive privilege; all activations audited.
- **[MOVA]** Mirror the distinction lightweightly: assignments carry
  effective periods (already true) and sensitive grants move to a
  *proposed, approved, active* lifecycle (Section 12) instead of
  just-in-time activation UI. Delegation acceptance (Section 9) follows the
  same governed pattern. No external IdP dependency is introduced
  (ADR-014 remains open; SSO is Phase 6).

### 3.4 Established ERP patterns (patterns only, not implementations to copy)

- **SAP authorization concept** (SAP Help, S/4HANA authorization
  concept documentation — https://help.sap.com/docs/SAP_S4HANA_ON-PREMISE ):
  **[ESTABLISHED]** authorization *objects* contain fields; organisational
  levels (company code, controlling area, plant) are fields inside the
  object, and authorizations are generated per org level. Lesson:
  **[MOVA]** scope dimensions belong *inside* the permission check
  (tenant, org, unit) — exactly the Section 6 chain — but MOVA implements this
  with explicit scope rows and typed rules, not generated profile soup.
- **Odoo security model** (groups + record rules, domain filters) —
  https://www.odoo.com/documentation/17.0/developer/reference/backend/security.html :
  **[ESTABLISHED]** groups bundle permissions; record rules filter rows
  by domain expressions per model. Lesson: **[MOVA]** record-level
  scoping must be server-enforced on every list/export (MOVA already
  requires this); dynamic domain strings become typed scope/attribute
  checks, never administrator-written expressions evaluated raw.
- **ERPNext/Frappe Permission Manager + workflow/delegation doctypes** —
  https://docs.frappe.io/erpnext/user/manual/en/permission-manager :
  **[ESTABLISHED]** admins compose roles from per-doctype permissions
  with user-permission scoping to specific records; Workflow doctype
  defines states/transitions with role-gated actions; Delegation
  reassigns workflow ownership. Lesson: **[MOVA]** customer role
  composition over a platform catalogue (already the MOVA model), and
  workflow *task* delegation distinct from *authority* delegation
  (Section 9) — ERPNext's conflation of the two is a cautionary example.
- **Workflow patterns** (van der Aalst et al., *Workflow Patterns*,
  Distributed and Parallel Databases, 2003): **[ESTABLISHED]** a
  catalogued set of control-flow patterns (sequence, parallel split/
  join, exclusive choice, multiple instances, cancellation) describes
  what real approval processes need; engines failing patterns fail
  real customers. **[MOVA]** the stage model in Section 11 supports sequence,
  parallel (quorum = pattern "multiple instances with threshold"),
  exclusive choice by condition, and return/cancel — and no more in v1.

### 3.5 Standards-adjacent references

- SCIM (RFC 7644, https://datatracker.ietf.org/doc/html/rfc7644) —
  **[ESTABLISHED]** provisioning model separating users/groups with
  external IDs. **[MOVA]** only the *separation* lesson is borrowed
  (identity is not assignment); SCIM endpoints are deferred (Phase 5/6).
- Effective-dated HR assignment practice (SAP/ERPNext employee
  assignment histories, temporal HR models generally):
  **[ESTABLISHED]** "current" assignments are a view over dated
  history; transfers close one row and open another, never edit in
  place. **[MOVA]** this is the backbone of Sections 4–5 and the fix for
  hierarchy-change history (Section 4.4).

---

## 4. Organisational structure model

### 4.1 Concepts (proposal)

- **`OrgUnitType`** (per organization; seeded from platform catalogue):
  `code` (stable, e.g. `legal_entity`, `division`, `department`, `unit`,
  `region`, `district`, `branch`, `site`, `warehouse`, `custom`),
  `label`, `description`, capability flags —
  `is_location`, `is_cost_bearing`, `can_contain` (default true),
  `is_system` (platform-seeded, label editable, code immutable).
  Administrator may add custom types; behaviour keys off flags and
  codes the platform defines, never off labels.
- **`OrganizationalUnit`**: tenant, organization, type, `code`
  (unique per org among non-retired), current `name`, `status`
  (active / suspended / retired — retire, never delete when referenced,
  per Architecture Section 18). History lives in placements (Section 4.3).
- **`UnitPlacement`** (structural containment, effective-dated):
  unit, parent unit (nullable = organization root child), `valid_from`,
  `valid_to`, reason, recorded_by. Exactly one open placement per unit
  at any instant (partial unique index), root units attach to the
  Organization itself.
- **`UnitRelationship`** (typed, non-hierarchical links, effective-dated):
  `from_unit`, `to_unit`, `relationship_type` from a governed list
  (`supports`, `operates`, `serves`, `hosts`, `funded_by`,
  `administratively_attached_to`), optional note. Used for matrix
  links that must **not** affect containment closure.
- **`UnitClosure`** (derived, rebuildable): ancestor-to-descendant pairs
  with depth, maintained transactionally on placement change.
  Denormalised read model; authoritative source is placements.

**[MOVA]** This is the hybrid the brief asks to decide between:
first-class typed units **and** configurable types — platform codes for
the ~10 concepts in Architecture Section 5.2, organization-extensible labels
and custom types on top. Sites/warehouses/cost-centres/projects below.

### 4.2 Where sites, warehouses, cost centres and projects live

- **Site** stays the existing operational record (address, operating
  facts) and gains `home_unit` (nullable, then backfilled) pointing at a
  unit whose type is `site` (or any unit, if the org models facilities
  as branches containing sites — allowed; constraint only if platform
  mandates, see ADR proposal Section 20). A site's *reporting* parent is its
  home unit's containment ancestors — so "which region is this site
  in?" is answered by closure, not by a site field. Business domains
  (inventory etc.) read site through this link.
- **Warehouse** (Phase 2 inventory domain) follows the same pattern:
  domain record + `home_unit`.
- **Cost centre** is a *dimension*, created as a unit of type
  `cost_centre` in v1 (so budgets/transactions can scope to it) — but a
  cost centre **need not sit in the management tree as a child of the
  department it funds**; it is linked by `UnitRelationship`
  (`funded_by`/`serves`) to its department. Containment is for custody
  and roll-up, not accounting lines.
- **Project/programme** becomes a first-class domain in Phase 4
  (Architecture Section 4.3). Until then, projects are units of type
  `project` for scoping purposes only. Scope references (Section 7) are
  typed (`unit` now; `project` when that domain lands) so no redesign
  is needed later.

### 4.3 Distinguishing the five relationship kinds

| Kind | Representation | Example | Affects closure? |
|---|---|---|---|
| Structural containment | `UnitPlacement` | District *contains* its sites; Region contains districts | Yes — the only closure edge |
| Management / reporting | Person-to-person `ReportingLine` (Section 5) and manager assignments (Section 5) | Site staff report to Site Manager, dotted-line to District Coordinator | No |
| Functional responsibility | `UnitAssignment.kind=functional_lead` or `UnitRelationship(functional_for)` | Central Finance Manager responsible for finance in 4 departments | No |
| Operational ownership | `UnitRelationship(operates)` / domain record owner fields | Operations unit operates 30 sites it does not contain | No |
| Access scope | `AccessScope`/`ApprovalAuthority` referencing units | "Approver for units in Region North incl. descendants" | Consumes closure; is not structure |

**[MOVA]** A unit has **exactly one structural parent at a time** in
v1. Multiple structural parents (full DAG) are rejected: closure,
cycle-safety, roll-up reporting and "which region owns this?" all
become ambiguous, and every source system that survives contact with
customers (SAP org levels, ERPNext departments are trees) chose a
tree for containment and side-links for everything else. Matrix
arrangements are expressed with `UnitRelationship` + assignments,
which is where they belong.

### 4.4 History, moves, merges/splits, cycles

- **Moves are effective-dated**: close old placement (`valid_to`),
  open new one. Historical transactions keep the unit IDs they
  referenced; "as-at" structure is reconstructed from placements +
  closure-as-at (implementation detail for the ADR).
- **Circularity prevention (Slice D guardrails already recorded in
  `IMPLEMENTATION_LOG.md` apply in full):** in one transaction,
  (a) reject placement if new parent is the unit or in its subtree
  (closure-table check), (b) exclusive structural lock on the affected
  subtree rows in deterministic order to serialise opposing concurrent
  moves, (c) a PostgreSQL cycle-check trigger as defence in depth
  covering inserts, updates and recursive traversal — no arbitrary
  depth cap. Concurrency test: two opposing reparents of A-under-B and
  B-under-A must leave exactly one winner and an acyclic tree.
- **Merge/split of units:** retire the losing unit(s) (status retired,
  effective date), open placements/transfers for children and
  assignments; never delete. Reports roll up by placement validity.
- **Administration without developers:** structure APIs + tree UI
  (Section 13), guarded by `organization.structure.read/manage` (Section 6);
  bulk import is Architecture Section 28 onboarding work, not v1 of this model.

### 4.5 Diagram — structure

```text
Organization (Head Office records, Slice C profile)
 |
 +-- UnitPlacement(CONTAINS, dated)--> OrganizationalUnit[legal_entity]
 |                                        |
 |                 +----------------------+-------------------+
 |                 v                      v                   v
 |           [region]               [division]          [department: Finance]
 |                 |                                          |
 |                 v                                          +-- UnitRelationship(functional_for) --> [department: Procurement]
 |           [district]            [branch]                   |
 |           /        \                |                      +-- UnitRelationship(funded_by) --> [cost_centre: FIN-2026]
 |      [site]      [site]          [unit]                [project: Donor X]  (side-link, not containment)
 |        |
 |        +-- Site (domain record, home_unit = this unit)
 |
UnitClosure: derived ancestor pairs from placements (rebuildable)
```

---

## 5. User membership and assignment model

### 5.1 Keep the gates, add the assignments

Existing gates unchanged: `User.is_active`, then `TenantMembership.is_active`,
then `OrganizationMembership.is_active` (middleware). New layer beneath
them — **who belongs where, and in what capacity**:

- **`UnitAssignment`**: tenant, organization, user, unit,
  `kind` in {`member`, `manager`, `deputy_manager`, `functional_lead`,
  `operational_lead`, `project_member` (reserved)}, `is_primary`
  (at most one primary *membership* per user per organization, for
  default-context convenience only — never for authorization),
  `effective_from/to`, `status` in {planned, active, suspended,
  revoked, ended} (normalised; expired computed), `assigned_by`,
  `reason`, `source` (api/import/system). History rows are never
  edited in place; corrections close and reopen.
- **`ReportingLine`**: user to manager (user), in the context of a unit,
  effective-dated, `line_type` in {`solid`, `dotted`}. A user may have
  several (matrix). This is a *person* relationship; it is **not**
  derived from unit containment and **not** identical to manager-of-unit.
  Workflow resolution (Section 11) may consult it ("requester's manager") but
  authorization never does.

### 5.2 Rules answering the brief's questions

- **Multiple everything:** a user holds many concurrent unit
  assignments (ICT member + Head Office member + manager of Region
  North + project member), many roles (Section 6), several reporting lines.
  Uniqueness is per (user, unit, kind, overlapping period).
- **Manager of a unit:** `UnitAssignment(kind=manager)`. At most one
  *primary* manager per unit at any instant (partial unique index on
  overlapping active rows) — resolves "several eligible managers" at
  the source. Co-managers, if a customer insists, are additional
  `manager` rows flagged non-primary, and workflow rules must say how
  to choose (Section 11 edge cases) rather than the schema pretending.
  `deputy_manager` is a named fallback, distinct from delegation (Section 9).
- **Temporary / acting:** assignments carry effective periods;
  *acting manager* is a `manager` assignment of kind `acting_manager`
  (or deputy promoted) for a bounded period — visibly different from
  delegation of authority (Section 9), because it changes who *manages the
  unit*, not who may exercise a specific approval.
- **Transfers:** close old assignment(s), open new; primary flag moves;
  audit + outbox `unit_assignment.*` events.
- **Exit:** deactivate memberships; a governed closure procedure ends
  open unit assignments, revokes delegations *from* the user, and
  suspends approval authorities (jobs in later phases; interim API
  commands + tests). Historical rows remain.
- **No title-driven access:** job title (free display attribute,
  future HR domain) never feeds evaluation. Only assignments,
  roles/scopes, authority grants and workflow rules do.

### 5.3 Diagram — user to organization

```text
User (identity)
 |-- TenantMembership (gate, existing)
 |-- OrganizationMembership (gate, existing, per org)
 |     |-- UnitAssignment[member]        -> Department:ICT        (primary)
 |     |-- UnitAssignment[member]        -> Site:HeadOffice, Site:North-3
 |     |-- UnitAssignment[manager]       -> Region:North
 |     |-- UnitAssignment[functional_lead] -> Department:Finance (finance function)
 |     |-- ReportingLine(solid)          -> User (ICT Head)
 |     |-- ReportingLine(dotted)         -> User (Project X Manager)
 |-- RoleAssignment(s)                   -> Role x AccessScope (Sections 6-7)
 |-- ApprovalAuthority grant(s)          -> scoped limits (Section 10)
 +-- Delegation(s) received/given        -> typed, capped (Section 9)
```

---

## 6. Role and permission model

### 6.1 What already exists — extend, don't replace

`Permission` catalogue (code-seeded), `Role` (tenant/org, `is_system`,
archived), `RolePermission`, role/assignment APIs with the
anti-escalation grant rule. Missing: role-admin UI (nav item is
"Planned"), templates/duplication/policy-impact tooling, templates
beyond owner/admin/member, lifecycle for sensitive bundles (Section 12).

### 6.2 Proposed role lifecycle

- **Origin:** `is_system` (platform template, seeded by migration,
  code immutable, label/description editable only by platform) vs
  organization-defined. System roles are *templates*: assigning
  "owner" today means the seeded bundle; a customer may duplicate it
  into their own "Director" role and edit the copy — allowed because
  duplication creates a new org role, never edits the system row in
  tenant scope (guard: system roles' permission sets are
  platform-managed; org edits require duplicate-first).
- **Lifecycle:** `draft`, `active`, `archived` (retire = archive; bundles
  frozen at archive; existing assignments keep resolving until an
  administrator revokes them — archiving must warn and list affected
  assignments, impact preview Section 12). Validity periods on assignment
  already exist; role-level validity is **not** proposed (assignment
  validity is the right grain).
- **Admin operations (phased):** create/edit/duplicate (API exists
  partially — extend), assign to scopes (exists), "who has this role /
  who would gain what" impact preview (new, Section 12).
- **Sensitive bundles:** roles containing `is_sensitive` permissions
  require maker-checker publication (Section 12 Tier 2).

### 6.3 Permission catalogue governance

- Definitions live in code, owned by the domain module that enforces
  them (extend today's `registry.py` pattern: each domain contributes
  `PermissionDefinition`s; a central registry aggregates and seeds).
  New definition fields proposed: `scope_kinds` (which scope types may
  grant it), `inheritance` (none|read|manage — Section 7), `sensitive`
  (exists), `requires_organization` (exists).
- Action verbs stay explicit: `.read .create .update .submit .review
  .approve .reject .return .cancel .reassign .export .configure
  .publish .manage .administer` — proposed catalogue examples in the
  brief map directly; collisions with existing codes
  (`organization.update` profile vs proposed example names) must be
  resolved by keeping **existing codes stable** and naming new
  structure codes distinctly, e.g. `organization.structure.manage`,
  `organization.unit_assignment.manage`, `authorization.delegation.*`
  (exists), `workflow.definition.publish`, `authority.grant.manage`.
- Customers compose bundles; they cannot create codes. Adding a code
  is a platform release (migration-seeded), tested like any permission.

## 7. Scope and inheritance model

### 7.1 Generalised AccessScope (proposal)

Today `AccessScope` supports only `tenant | organization | self`, and
`include_descendants` is inert. **Proposal:** add `unit` scope kind
with nullable `unit_id` (exactly one of tenant/organization/unit/self
per row, validated in service layer, matching existing style).
The evaluator gains a *target context*: the unit(s) the target record
belongs to (via its `home_unit`, owning unit, or department/site FK —
domain-owned mapping, never client-supplied).

Evaluation becomes: permission granted by an effective-dated,
non-revoked assignment **and** scope covers target:

| Scope | Covers |
|---|---|
| tenant | everything in tenant (org membership still required) |
| organization | everything in that org |
| unit, `include_descendants=false` | that unit only (by placement at evaluation date) |
| unit, descendants per §7.2 policy | unit + placed descendants, only for permissions whose registry policy allows it |
| self | records owned by/assigned to the actor |

### 7.2 Per-permission inheritance policy

Registry field `inheritance: none | read | manage` (proposal, §6.3):

- `none` — descendants never inherited (default; all sensitive/financial/HR).
- `read` — descendant *visibility* only (list/get), never mutation.
- `manage` — descendant management permitted (e.g. structure maintenance
  inside a region).

Rules: (a) no inheritance crosses organization or tenant boundaries;
(b) a unit flagged `sensitive_boundary` (proposal flag on
`OrganizationalUnit`: finance/HR/payroll subtrees) blocks `read`
inheritance for permissions marked `sensitive` unless granted
explicitly at/below the boundary; (c) finance/HR *approval* authority
is never inherited (§10 is a separate, explicit grant);
(d) cross-site/cross-department access requires an explicit scope at
the common ancestor (or functional scope, §7.3) — never adjacency;
(e) exclusions (deny-overrides on specific units) are **designed-in
but deferred to Phase 2** (D1 ships without; see §19) to keep the
first increment auditable and simple.

### 7.3 Functional (non-structural) scope

A Finance Manager "across several departments" is expressed as an
organization-scoped (or multi-unit) assignment of a finance role, or
as `ApprovalAuthority` (§10) — not by making finance a parent of
departments. Structure (containment) is never bent to express function.

### 7.4 Worked micro-examples

- *Site Manager, Site A:* scope `unit=Site A, descendants=false`,
  operational permissions `inheritance=none`. Sees exactly Site A.
- *Regional Manager, Region R:* scope `unit=Region R`,
  operational read `inheritance=read`. Sees districts/sites below R
  for visibility; approving a finance request still needs an §10
  authority grant scoped to R with a limit.
- *Head of Finance (org-wide):* organization scope, finance
  permissions; sensitive-boundary units still require explicit
  below-boundary grants for `sensitive` permissions.

Effective scope must be inspectable: an "effective access" view
(§17) listing, per user, permissions × scopes × period, so
administrators can answer "what can X see?" without reading tables.

## 8. Management and reporting relationships

- **Manager of a unit** = the user holding an active `UnitAssignment`
  kind=`manager` on that unit at the relevant date. At most one
  primary manager per unit at a time (service-enforced + partial
  unique index per unit/kind=`manager` for overlapping periods —
  proposal; see ADR-033 note). Vacancy is legal: no manager ⇒
  workflow resolution falls back per §11 rules, never fabricates one.
- **Acting/deputy manager** = `UnitAssignment` kind=`acting_manager` /
  `deputy_manager` with its own effective period (§9). A deputy is
  *next in line for routing*, not an automatic permission holder.
- **Reporting lines** (`ReportingLine`, person-to-person, §5) answer
  "who does this person's work route to?" (e.g. dotted-line project
  manager). They are **routing hints only — never authorization**.
  `requester_manager` workflow rules may consult them; permission
  evaluation must not.
- Multiple reporting relationships are allowed (solid + dotted);
  workflows name which line they use, explicitly, per step.
- Transfers: close old `UnitAssignment`/`ReportingLine` rows
  (`valid_to`), open new ones; `is_primary` membership row moves
  similarly. History is never rewritten (§4.4).

> **Proposal vs existing:** none of §7–§8 exists in code today except
> the inert `include_descendants` field. Everything here is design.

## 9. Delegation and acting appointments

### 9.1 Critical existing defect — must land before any delegation API

The current `authorization/services.py` delegation evaluation grants
the delegate the **entire source role bundle** of the delegating
assignment, with no subsetting, no amount cap, no acceptance step.
No delegation API is exposed yet, so the flaw is dormant (no route in
`api/urls.py`). **ADR-030 (proposed) must retire this semantics
before D3 ships any delegation endpoint.** This is the single most
important security finding of this discovery.

### 9.2 Four concepts that must not be conflated (proposal)

| Concept | Meaning | Representation |
|---|---|---|
| Task reassignment | "Someone else works on this already-assigned task" | Workflow execution event (Phase 2), no authority change |
| Authority delegation | "Act with *part* of my authority, for a bounded purpose/period" | `Delegation` entity (below) |
| Acting appointment | "You *are* the manager of unit U until V" | `UnitAssignment` kind=`acting_manager` (+ scoped role assignment if needed) |
| Temporary grant | "You additionally hold role/permissions for a period" | Ordinary effective-dated `RoleAssignment` with `source=temporary_grant` |

One governed entity with an explicit `kind` column is recommended
for authority delegation; the other three are *not* delegations and
must not be implemented by abusing the delegation table.

### 9.3 Delegation entity (proposal)

Extend existing `Delegation` (today: `from_assignment → to_membership`,
effective dates, active/revoked) with:

- `kind`: `authority | approval | monitoring` (monitoring = read-only oversight).
- `permission_subset`: explicit list, must be ⊆ permissions the
  delegator effectively holds **at grant and at use** (re-checked at
  evaluation; if the source assignment is revoked/expired, the
  delegation is void — never outlives its source).
- `scope`: copied-or-narrower unit scope; narrowing only.
- `max_amount` + `currency` (nullable): for approval delegations;
  ≤ delegator's own `ApprovalAuthority` limit (§10); never exceeds source.
- `categories` / transaction types: subset only.
- `acceptance`: status `pending → accepted | declined | expired`;
  acceptance mandatory for approval/monitoring-sensitive kinds,
  optional-but-recorded for others. A pending delegation grants nothing.
- `can_redelegate = false` in v1: delegations are not delegable
  sources — no chains, no laundering. Re-delegation is a Phase-2+
  question requiring its own ADR.
- Mandatory `valid_from`/`valid_to`; org-configurable maximum
  duration (proposed default cap ~90 days, product decision Q6).
  No open-ended delegations.
- `approved_by` (maker-checker, Tier 2 in §12) required when the
  delegation carries financial limits or sensitive permissions.
- Revocation is immediate: evaluator checks status + period on
  every request; revoking the source revokes downstream effect.

### 9.4 Acting appointments (proposal)

An acting manager is a `UnitAssignment(kind=acting_manager)` plus,
*separately and explicitly*, any scoped role assignments and/or a
capped approval delegation. Nothing is inherited automatically from
the absent manager's job title or bundle. On expiry the assignment
rows lapse; the original manager's rows were never mutated.

### 9.5 Audit of acting-as (gap G7 fix, proposal)

`AuditEvent` must gain nullable `organization_id`, `acting_for_user_id`,
and `delegation_id` (and `source_assignment_id` where relevant), so
every decision taken under delegation records **both** identities:
the actor who clicked and the principal whose authority was used.
Historical approvals keep the snapshot of who acted for whom (§11).

## 10. Approval authority model

Approval authority is **not** a role and **not** a job title. It is a
separate, personal, governed assignment — because expressing
"approve procurement ≤ X in Region R until date D" as role×scope×
limit combinations explodes combinatorially and hides the limit
inside a bundle nobody audits as money.

### 10.1 ApprovalAuthority entity (proposal)

| Field | Notes |
|---|---|
| `holder` (User) | Personal — authority attaches to a person, not a post |
| scope | typed scope (unit/organization, §7) |
| `transaction_types[]`, `categories[]` | e.g. procurement, travel; sub-categories optional |
| `max_amount` Decimal + `currency` (nullable = no monetary limit) | Org-configurable; money is `Decimal` per Arch §18 |
| `budget_holder` flag / `cost_centre_id` nullable | Budget-holder resolution (§11) |
| effective period, `status` | `proposed → active → suspended/revoked/expired` |
| `granted_by`, `approved_by` | Tier-2 maker-checker for grants/limit rises (§12) |
| `delegable` bool, `max_delegable_amount` | Caps §9 delegation of this authority |
| `source_assignment` nullable FK | Provenance only; evaluation does not depend on it |

Every row carries `tenant_id` + `organization_id` (Arch §3.4), FORCE
RLS, audit + outbox on every transition, in the existing style.

### 10.2 Runtime resolution (proposal)

For a transaction (type, category, amount, currency, owning unit,
cost centre, requester), `ApprovalAuthority` resolver returns
eligible holders where: status active, today ∈ period, scope covers
target unit, type/category match, and (amount ≤ `max_amount` OR
amount is null-limit). **Insufficient limit never auto-approves:**
the resolver escalates to the next amount band / tier configured in
the workflow (§11), and records the routing decision. Currency
mismatch with no approved conversion ⇒ escalate to a null-limit or
org-treasury holder; silent FX conversion is prohibited (decision
Q5, §20).

### 10.3 Why not "a role with an approval permission"

Roles answer "what actions exist?"; authority answers "who may
commit this organization to *this* spend, here, up to *this* amount,
until *this* date?" Conflating them forces either unsafe bundles
(every approver gets org-wide approve) or role proliferation.
Workflow steps may still resolve via `role_holder` (§11) for
non-monetary reviews — that is configuration, not authority.

## 11. Configurable workflow model

Architecture §7 requires versioned workflows, transaction snapshots,
simulation and sequential/parallel/quorum/conditional routing.
**Nothing of this exists in code today.** The proposal splits it
into a *definition* plane (D4, next roadmap phase) and an *execution*
plane (Phase 2, consumed by the first operational domain — do not
build an engine with no consumer).

### 11.1 Definitions (proposal — Phase 1.2-D4)

- `WorkflowDefinition`: org-scoped, `code` + domain + transaction-type
  matcher (type/category/amount-band predicates), status, current
  published version pointer.
- `WorkflowVersion`: **immutable once published**. Stages as
  validated structured data (JSON validated by typed schema at
  write time — no free-form code/expressions evaluated at runtime):
  - step kind: `sequential` | `parallel_quorum` (`quorum_n`, `quorum_of`);
  - `approver_rule`: typed (see §11.2), never a hard-coded user ID;
  - condition guard: typed predicate (amount bands, category,
    department/site/project match) evaluated against the transaction —
    declarative comparisons only;
  - remediation: `reject` (terminal) | `return_for_correction`
    (to requester, `max_returns` then terminal);
  - `sla_hours`, `reminder_after_hours`, `escalate_after_hours`
    (escalation target = rule, e.g. next tier), `allow_reassign`,
    `allow_delegate` per step.
- Lifecycle: `Draft → Validated/Simulated → Published (immutable) →
  Active → Retired`. Exactly one Active version per definition at a
  time (effective-dated). Rollback = publish a *new* version whose
  content equals an old one — published rows are never edited.
- Simulation: dry-run resolver against sample transactions +
  structural validation (no unresolved rules, SoD satisfiable,
  every amount band has a reachable terminal approver). Simulation
  results are recorded with the publish event.
- Publication is Tier-2 maker-checker (§12) with reason + impact
  preview ("in-flight transactions affected: none — snapshots bind
  them", §11.4).

### 11.2 Dynamic approver resolution (proposal)

| Rule | Resolves to |
|---|---|
| `unit_manager` | active `manager`/`acting_manager` of transaction's owning unit (walk placements ancestors if the unit has none) |
| `requester_manager` | requester's solid `ReportingLine` target (or manager of requester's primary unit) |
| `role_holder` | active holders of role R within scope S (non-monetary steps) |
| `authority_holder` | §10 resolver result for type/category/amount/scope |
| `budget_holder` | holder of `ApprovalAuthority` for the transaction's cost centre/project |
| `functional_lead` | `UnitAssignment(kind=functional_lead)` on the relevant unit |
| composition | deputy/fallback chain: acting → deputy → escalate |

No user IDs in definitions. Resolution happens **at step activation**
and the result is snapshotted (§11.4); absence handling is by SLA
escalation, not by guessing a person.

### 11.3 Execution (proposal — deferred to Phase 2)

`WorkflowInstance` (transaction ref, definition+version pinned,
status) and `StepInstance` (resolved approver(s), authority snapshot
ref, deadline, outcome, acting-as identities) — appended, never
rewritten. Timers/escalations need a durable worker: **ADR-020
(worker choice) is open and blocks execution**, not definitions.
Reassignment creates a new step assignment event; it never edits
history. Cancellation/resubmission create new instances linked to
the cancelled one.

### 11.4 Snapshots and mid-flight change

At submission the instance pins: workflow version ID, resolved
approver chain, each approver's authority evidence (limit, scope,
delegation ref if acting), and the SoD checks applied. Later
definition changes, reorgs, delegations or limit changes **do not**
rewrite in-flight instances. Controlled migration of in-flight
items is an explicit, audited administrative procedure (Phase 2+),
never an automatic side effect of publishing.

### 11.5 Edge cases at runtime (proposal)

| Case | Behaviour |
|---|---|
| No manager assigned | Step parks `awaiting_resolution`, org admins notified; never auto-approve, never pick "a" manager silently |
| Several eligible | Parallel-quorum step, or first-accepts per config; resolver records candidate set |
| Approver inactive/absent | SLA reminder → escalation rule fires; delegation only if `allow_delegate` |
| Delegation expires mid-step | Step re-resolves from snapshot chain; expired delegate's pending action void |
| Approver = requester | SoD block (§11.6) → escalate to next tier |
| Insufficient limit | Amount-band routing to higher `authority_holder`; requester informed, not silently re-routed |
| Department/site reorganised | Snapshot governs; new manager sees item only via explicit reassignment |
| Workflow changed mid-flight | Old version governs the instance (§11.4) |

### 11.6 Separation of duties (proposal)

Declarative, org-configured rules evaluated server-side at step
activation and at decision: requester ≠ approver; maker ≠ checker
for Tier-2 publications; receipt ≠ payment release (domain rule,
Phase 2); approver must not be delegate of the requester for the
same step; configuree ≠ sole approver of own grant. Violations deny
with reason `sod_violation` (existing reason-coded decision style)
and route to escalation — they are never warnings.

## 12. Configuration governance

Not everything editable is equally safe. Three tiers (proposal;
fulfils the intent of open ADR-025 — see §20):

| Tier | Changes | Control |
|---|---|---|
| **T1 — immediate, audited** | Renames/descriptions; add unit; open non-sensitive unit assignments; revoke/suspend anything; retire draft | Authorized permission holder; audit + outbox; reason optional |
| **T2 — maker-checker publication** | Sensitive role bundles; `ApprovalAuthority` grants & limit rises; workflow publish/activate; monetary delegation approval; widening inheritance `none→read/manage`; `sensitive_boundary` changes; structural moves of large subtrees | Distinct approver (maker ≠ checker); reason **required**; impact preview; effective date; optimistic locking |
| **T3 — platform code only** | New permission codes; inheritance-policy semantics; security-critical flags; evaluator rules | Platform release with migration-seeded catalogue + tests |

Mechanics for all tiers: `reason` recorded; impact preview answers
"who gains/loses what, how many in-flight items affected (must be
none by snapshot design)"; optimistic locking via a `version`
integer on mutable configuration rows (concurrent edits conflict,
never last-write-wins — money/approvals rule, Arch §6); generalised
anti-self-escalation — the existing actor-must-hold-granted-permissions
check extends to: nobody approves their own T2 grant, and the
`owner` system role confers **no** governance bypass (it is just a
bundle). Removals/revocations stay T1-immediate: governance must
never delay *withdrawing* access.

## 13. Security and audit implications

Extended authorization chain (proposal, extends Arch §6):

> authenticated identity → active account → tenant membership →
> organization membership → role/permission → **scope covers target**
> → resource relationship → workflow assignment → authority/limits →
> policy/SoD constraints → allow/deny **with reason**.

- **Evaluation is per-request against the database** (existing
  pattern; `AuthorizationDecision` reason codes). Therefore:
  revocation, expiry and suspension take effect immediately — no
  session claims to invalidate, no stale-token window. Background
  jobs, exports, downloads and sync endpoints **must** call the same
  evaluator with an explicit actor + target context; offline-queued
  commands are re-evaluated at sync (ADR-004/005), never trusted
  from client-cached rights. There is no last-write-wins for
  approvals, money or custody, ever.
- **RLS (proposal):** tenant/organization policies remain the
  database backstop in v1 — unchanged FORCE RLS, transaction-local
  `set_config`, `mova_app` least privilege (ADR-003/015). Unit-level
  RLS is **deferred** and recorded as an accepted risk in ADR-029:
  sub-organization isolation is enforced by the application
  evaluator + scope checks until a measured need (and a proven
  policy design) justifies it. RLS remains defence-in-depth, never
  the authorization mechanism itself.
- **Explainability:** sensitive and delegated decisions persist an
  `AuthorizationDecision` record (who, what permission, scope
  matched, delegation/authority ref, reason) queryable by auditors;
  routine reads need not persist every decision (decision Q7).
- **Audit extensions (gap G7):** `organization_id`, `acting_for_user_id`,
  `delegation_id` on `AuditEvent` (§9.5); append-only; outbox events
  for every governance transition.
- **Concurrency:** placement moves, threshold edits and delegation
  grants use row locks / optimistic `version` checks inside the
  transaction (existing `SET CONSTRAINTS ALL IMMEDIATE` RLS
  discipline); opposing concurrent moves fail cleanly (§4.4).
- Frontend hiding is presentation only. Every rule above is
  server-side; API tests must prove denial, not just UI absence.

## 14. Proposed conceptual data model and capability mapping

Everything below is **proposal**; only rows marked *(exists)* are in
code today. Every new table carries `tenant_id` (+`organization_id`),
UUID7 keys, UTC effective periods, retire-don't-delete (Arch §18).

| Capability | Owning module | Concepts |
|---|---|---|
| A. Organisational structure | `organizations` (extend) | `OrganizationUnitType`, `OrganizationalUnit`, `UnitPlacement`, `UnitRelationship`, `UnitClosure`, `Site.home_unit` |
| B. Membership & assignments | `identity` (extend) | `TenantMembership` *(exists)*, `OrganizationMembership` *(exists)*, `UnitAssignment`, `ReportingLine` |
| C. Role & permission catalogue | `authorization` (extend) | `Permission` *(exists)*, `Role` *(exists)*, `RolePermission` *(exists)*, definition fields §6.3 |
| D. Scoped authority assignments | `authorization` (extend) | `RoleAssignment` *(exists)*, generalised `AccessScope` *(exists, tenant/org/self only)* |
| E. Delegation & acting | `authorization` (extend) | `Delegation` *(exists, semantics defective §9.1)*, `UnitAssignment` acting kinds |
| Approval authority (in D/E) | `authorization` (extend) | `ApprovalAuthority` (§10) |
| F. Workflow definitions | **new `workflow` module** | `WorkflowDefinition`, `WorkflowVersion` (D4) |
| G. Workflow execution | `workflow` (Phase 2) | `WorkflowInstance`, `StepInstance`, snapshots (blocked on ADR-020) |
| H. Configuration governance | cross-cutting | Tier checks in services (§12), `AuditEvent` *(exists)*, outbox *(exists)* |

```
Tenant 1──* Organization 1──* OrganizationalUnit *──1 UnitPlacement──* OrganizationalUnit (parent)
                              │  *──* UnitRelationship (typed, non-structural)
organization ──1──* UnitType (seeded catalogue)
User 1──* TenantMembership ──* OrganizationMembership 1──* UnitAssignment *──1 OrganizationalUnit
     1──* ReportingLine (person→person, routing only)
Role 1──* RolePermission *──1 Permission (code-seeded catalogue)
RoleAssignment ──► AccessScope (tenant|organization|unit|self) ──► OrganizationalUnit?
ApprovalAuthority ──► holder(User), scope, types/categories, Decimal limit
Delegation ──► from RoleAssignment/ApprovalAuthority ──► to OrganizationMembership (subset, capped*no chains*)
WorkflowDefinition 1──* WorkflowVersion(immutable) ──► stages ──► approver_rule ──► resolver (§11.2)
WorkflowInstance(Phase2) ──► StepInstance ──► snapshot(approver, authority ref, acting-as)
```

Module boundaries are preserved: domains never write authorization
tables directly; they evaluate through `authorization` services and
react to outbox events. `workflow` depends on `authorization` and
`organizations` resolution services — never the reverse.

## 15. Representative scenarios (all proposal, same primitives)

**Org 1 — Small company.** One `legal_entity` root; `department`
units (Finance, Operations, Admin); two `branch` units placed under
the root; staff hold `UnitAssignment(member)` in a department and
`project_member` on projects. Director = org-scoped role + a
high-limit `ApprovalAuthority`; department managers = unit-scoped
assignments, `inheritance=none`. Workflow: requester → department
manager (`unit_manager`) → finance (`authority_holder`, finance
category). No custom code; types created by an admin from the seeded
catalogue.

**Org 2 — Multi-site NGO (30 sites).** Root → `region` units →
`district` units → `site` units; `Site.home_unit` binds operational
site records. Site Manager: unit scope on one site. Multi-site
manager: three unit-scoped assignments (one per site) — no new role.
Regional Manager: unit scope on the region, `inheritance=read` for
operational visibility, **plus** an `ApprovalAuthority` (region
scope, operational category, Decimal limit). District Coordinator:
`ReportingLine`/assignment for support routing, read-only scope —
coordination without operational authority. Donor rules: workflow
conditions route by `project` unit/cost centre to `budget_holder`.
Central finance/procurement: organization-scoped functional grants
(§7.3), review steps distinct from approval steps. Reorg = placement
moves; snapshots protect in-flight approvals.

**Org 3 — Multi-branch enterprise.** Root with `branch` units;
shared `department` units (Finance, Procurement, Warehouse) placed
under root and side-linked to branches via `UnitRelationship`
operational rows (functional responsibility ≠ containment).
Branch Manager: unit scope on branch. Warehouse Manager:
`warehouse` unit + `ApprovalAuthority(…inventory categories…)`;
Storekeeper: warehouse-scoped operational role, no approval
authority. A procurement request routes branch manager →
procurement authority holder → finance — configured per type.

**Org 4 — Matrix.** Employees: `member` of functional department +
`project_member` of a `project` unit (placed under root or linked
by relationship). Project Manager: `manager` of the project unit with
project-scoped operational role (limited verbs, `inheritance=none`);
Department Head: solid-line manager — `ReportingLine` solid to dept
head, dotted to project manager. Financial approval follows
`ApprovalAuthority` by cost centre, independent of both lines.
Two axes, zero special-casing.

**Org 5 — Temporary management.** Regional Manager takes leave.
Admin creates `UnitAssignment(kind=acting_manager)` for the District
Manager on the region (bounded dates) **and** an `ApprovalAuthority`
delegation (§9.3): subset of categories, cap ≤ source limit,
`pending → accepted`, Tier-2 approved because monetary, fixed
expiry. Acting manager reviews/approves within the cap; decisions
audit-record *both* identities. On expiry everything lapses
automatically; the substantive manager's rows were never touched;
approvals made during the window keep their snapshots.

All five run on §§4–12 primitives with organization data only —
no per-customer code paths.

## 16. Edge cases and failure handling

| Case | Handling (proposal) |
|---|---|
| Cycle attempt / concurrent opposing moves | Rejected at service layer (§4.4); closure rebuild in same tx |
| Vacant manager | Legal; workflow parks + notifies (§11.5) |
| User exit | Close memberships/assignments (status), revoke sessions path exists today; history retained; delegations from/to void |
| Delegation outlives source | Void at use (re-check §9.3); grant-time check warns |
| Re-delegation attempt | Denied v1 (`can_redelegate=false`) |
| Over-limit at every tier | Park + escalate to org admin/finance; never auto-approve |
| Self-grant / self-approval of T2 change | Denied (`sod_violation`); §12 |
| Concurrent threshold/config edits | Optimistic `version` conflict; second writer re-reads |
| Retired workflow with drafts | Drafts orphaned read-only; must re-base on new version to publish |
| Sensitive widening attempt | Inexpressible via inheritance policy (`none` default); requires explicit below-boundary grant + T2 |
| Offline command replayed after revocation | Server re-evaluates at sync; deny with reason (ADR-004/005) |
| Reorg during approval | Snapshot governs (§11.4); new manager needs explicit reassignment |
| Empty structure (new org) | Root unit auto-created at org provisioning; org/tenant scopes keep working before any units exist (§2.4) |
| Closure table drift after failed move | Rebuild function + consistency test (§4.4/ADR-033) |

## 17. Proposed API and domain boundaries

No endpoint below exists today unless marked *(exists)*. All new
endpoints follow existing conventions: server-resolved tenant/org
context (§2.1), deny-by-default evaluator, reason-coded denials,
audit + outbox in the same transaction, OpenAPI schema updated.

| Module | Endpoints / services (proposal) | New permissions |
|---|---|---|
| `organizations` (extend) | Unit types CRUD; units tree (`GET tree?at_date=`), unit CRUD, `POST units/{id}/move` (T2 for large subtrees), placements history, relationships CRUD; `Site.home_unit` on existing site endpoints *(sites exist)* | `organization.structure.manage`, `organization.structure.read` |
| `identity` (extend) | Unit-assignment CRUD (member/manager/acting/deputy/functional/project), reporting-line CRUD, assignment history per user | `organization.unit_assignment.manage` |
| `authorization` (extend) | Roles CRUD/duplicate/retire *(exist, basic)*; assignments *(exist)* plus unit scopes; **authority-grants** CRUD + suspend/revoke; **delegations** create/accept/decline/revoke (only after ADR-030); `GET users/{id}/effective-access` | `authority.grant.manage`, `authorization.delegation.create/accept/revoke` |
| `workflow` (new, D4) | Definitions CRUD (draft), `POST validate`/`simulate`, `publish` (T2), `retire`; execution endpoints Phase 2 | `workflow.definition.manage`, `workflow.definition.publish` |
| Domains (future) | Consume resolver services + events only; never write the tables above directly | domain-owned (§6.3) |

Frontend (presentation only): organization tree view, assignment
admin screens, role editor with computed impact preview, authority/
delegation admin. The shell's "Planned" labels for Sites/Roles
(`app-shell.tsx`, §2.2) are removed incrementally as each surface
lands, never ahead of the backend capability.

## 18. Migration and compatibility considerations

**Additive only.** New tables/columns; no renames or destructive
changes to `Organization`, `Site`, memberships, roles. Existing
tenant/org-scoped assignments keep working unchanged (§2.4).

**Backfill (proposal, one migration per step):** seed the platform
unit-type catalogue; create a root `legal_entity` unit per existing
organization; create a `site` unit per existing `Site` and set
`home_unit`; build `UnitClosure` in the same migration.

**Freeze the legacy membership `role` string** (§2.2): stop writing
new code paths that read it once role assignments cover the same
ground; removal is a later, separate migration with data audit.

**Delegation semantics (§9.1) must change before the first delegation
API in D3.** The window is open now: no API and no production
delegation data exist, so retiring whole-bundle semantics is a
code-only change. Waiting until an API ships makes the same fix a
data migration under live grants.

Every migration follows existing discipline: FORCE RLS policies for
`mova_app`, migrator-owned DDL, `SET CONSTRAINTS ALL IMMEDIATE`
(ADR-015), clean-database run plus RLS isolation suite plus backend
CI green before merge. SQLite unit results are never presented as
PostgreSQL/RLS proof (AGENTS.md).

The closure table (§4.4) ships with a rebuild routine and a
consistency test; if ADR-033 instead selects recursive-CTE-only (no
closure table), only §4/§14 change and module boundaries are
unaffected.

## 19. Recommended phased implementation roadmap

| Step | Scope | Depends on |
|---|---|---|
| **Phase 0 — decisions** | Approve ADRs 028–034 (§20); record delegation-API prohibition until ADR-030 lands | This proposal |
| **1.2-D1 — Structure foundation (RECOMMENDED NEXT INCREMENT)** | Unit types + units + effective-dated placements + closure; typed relationships; cycle/concurrency tests; retire-don't-delete; `Site.home_unit` backfill; `UnitAssignment` + `ReportingLine` APIs; minimal tree/assignment UI; audit + outbox; RLS suite | ADR-028, ADR-033 |
| **1.2-D2 — Unit scopes + role administration** | Generalised `AccessScope`, per-permission inheritance policy, `sensitive_boundary`; role editor UI with effective-access/impact preview; anti-self-escalation generalized | D1, ADR-029, ADR-034 |
| **1.2-D3 — Authority + delegation** | `ApprovalAuthority` + resolver; **delegation redesign (ADR-030)** before any delegation API; audit acting-as fields (G7); SoD v1 rules; delegation/authority admin UI | D2, ADR-030, ADR-031 |
| **1.2-D4 — Workflow definitions** | `workflow` module: definitions, immutable versions, typed stage schema, simulation/validation, T2 publication; **no execution engine yet** | D3, ADR-032, ADR-034 |
| **Phase 2 — Execution with first consuming domain** | Instances/steps/snapshots, timers/escalation via durable worker; first domain (e.g. procurement or finance requests) consumes it | ADR-020 (worker — still open), D4 |
| **Later (anticipate, do not build early)** | Scope exclusions UI; project scopes when the project domain lands (Phase 4); controlled in-flight migration tooling; re-delegation chains; SCIM/SSO (Phase 6); generic ABAC re-evaluation trigger (§3.1) | Respective phases/ADRs |

**Foundation required now** (costly to retrofit): effective-dated
placements/assignments, typed non-structural relationships, the
registry-owned permission catalogue with `scope_kinds`/
`inheritance` fields, audit acting-as columns, and the ADR-030
delegation fix while it is still code-only.

**Required for the first operational MVP** (Phase 2 exit): D1–D4 plus
execution with its first consuming domain, worker timers, SoD, and
the migration/RLS discipline of §18.

**Explicitly deferred:** generic ABAC/XACML engine, visual BPMN
designer, unit-level RLS, re-delegation chains, scope-exclusion UI,
in-flight migration tooling, notification channels beyond the
existing outbox. None of these block D1.

D1 is deliberately *not* a department/site CRUD screen bolted onto
hard-coded fields: it lands the typed structure + assignment model
on which D2–D4 and every later domain stand, with the tree UI kept
minimal.

## 20. Risks, unresolved questions, and decisions requiring approval

### 20.1 Proposed ADRs (not yet written — approval required)

**ADR-028 — Organisational structure:** single structural containment
tree per organization (effective-dated placements) plus separate
typed relationships; organization-extensible unit types governed by
platform capability flags (§4). *Why:* one tree answers "where does
this sit *now*?" unambiguously; everything non-hierarchical is an
explicit relationship, never a bent tree.

**ADR-029 — Scoped authorization:** generalised unit scopes with
per-permission inheritance (`none|read|manage`), sensitive-default
`none`; tenant/organization RLS retained, unit-level RLS deferred as
an accepted risk with a re-evaluation trigger (§13). *Why:* scope is
the missing half of the current evaluator; RLS at unit granularity
is unproven complexity for v1.

**ADR-030 — Delegation redesign:** retire whole-bundle delegation
(§9.1 defect); subset-only, capped, acceptance-aware, no chains in
v1, mandatory expiry, acting-as audit. *Why:* the current semantics
are unsafe to expose; the fix is code-only only until an API ships.

**ADR-031 — Approval authority as a separate governed assignment**
(§10), distinct from roles and job titles, with Decimal limits and
Tier-2 grant governance. *Why:* money authority must be auditable as
money, not hidden inside permission bundles.

**ADR-032 — Workflow definitions, versions, snapshots:** immutable
published versions, typed stage schema, simulation before publish,
per-transaction snapshots; execution deferred to Phase 2 with its
first consuming domain (§11). *Why:* §7 compliance without building
an engine with no consumer.

**ADR-033 — Hierarchy representation:** closure table (with rebuild
routine + consistency test) vs recursive-CTE-only. *Recommendation:*
closure table for Phase 1 scale *if* D1 tree operations need
ancestor/descendant queries in hot paths; otherwise CTE-only is
simpler and correct. Either way placements remain the source of
truth. *Decision needed before D1.*

**ADR-034 — Configuration governance tiers** (§12): T1/T2/T3 split,
maker-checker publication, mandatory reason + impact preview,
optimistic locking. This also discharges the intent of the open
ADR-025 (configuration versioning model, Phase 1).

Also still open from the register: ADR-020 (durable worker choice —
blocks Phase-2 workflow timers/escalation, not D1–D4 definitions).

### 20.2 Risks

| Risk | Mitigation in this design |
|---|---|
| Delegation laundering (authority widened via delegate) | Subset-only + caps + no chains + re-check at use (§9); ADR-030 first |
| Scope misconfiguration silently over-shares | `inheritance=none` default; effective-access preview (§7.4); T2 for widening (§12) |
| Hierarchy corruption (cycles, lost subtrees on move) | Service-layer cycle checks, concurrency control, closure rebuild + tests (§4.4) |
| Over-generalisation (model serves no real org well) | Capability flags over label-matching; D1 kept minimal; §15 scenarios as acceptance tests |
| Engine without consumer (workflow built, unused, rots) | Definitions in D4; execution only with first Phase-2 domain (§19) |
| Thinner sub-organization isolation (no unit RLS) | Recorded accepted risk (ADR-029); evaluator + tests are the control; revisit trigger defined |
| Admin UX complexity causing dangerous misconfiguration | Impact preview, Tier-2 maker-checker, plain-language effective-access view (§12, §17) |

### 20.3 Open product-owner questions

**Q1.** Who may create organization-defined unit types (org admin
T1, or platform-seeded only in v1)? *Recommendation:* seeded
catalogue in D1; org-defined types after D2 governance exists.

**Q2.** Co-managers: allow two primary managers per unit in v1?
*Recommendation:* no — at most one primary + acting/deputy kinds.

**Q3.** Which delegations require a second approver? *Recommendation:*
any monetary or sensitive-permission delegation (Tier 2); plain
monitoring delegation single-step.

**Q4.** May approval authority be granted to a *role* (role-mediated)
as well as a person? *Recommendation:* personal grants only in v1;
role-mediated authority re-evaluated after Phase 2 evidence.

**Q5.** Limit currency mismatch: block, convert, or dual-limit?
*Recommendation:* block/escalate (§10.2) until treasury/FX policy
exists; never silent conversion.

**Q6.** Maximum delegation duration and any aggregate caps (total
delegated exposure per delegator)? *Recommendation:* org-configurable
cap, default ~90 days; aggregate caps deferred with re-delegation.

**Q7.** Persist every authorization decision, or only sensitive/
delegated ones? *Recommendation:* sensitive/delegated always;
routine reads sampled/off (§13).

**Q8.** Confirm `ReportingLine` is routing-only and may never feed
permission evaluation (§8)? *Recommendation:* yes, confirm and
record in ADR-028 or ADR-029.

### 20.4 Consistency check against the discovery brief

All five representative organizations (§15) run on the same
primitives with no customer-specific code; multi-site and
multi-department users hold concurrent assignments (§5); roles are
customisable from the platform catalogue without inventing backend
permissions (§6); approval authority is independent of job title
(§10); delegation is constrained, capped and auditable (§9);
workflow changes cannot rewrite historical transactions (§11.4);
tenant/organization boundaries remain enforceable server-side with
RLS as backstop (§13); delivery is incremental (D1→D4→Phase 2, §19).
Areas genuinely needing a product-owner decision are Q1–Q8 above —
nothing else in the brief is blocked on research.

## Appendix — Sources

Authoritative project sources (repository): Architecture v2.0
(`docs/architecture/MOVA_Enterprise_System_Architecture_v2.0.md`),
`docs/decisions/ADR-REGISTER.md`, roadmap and implementation log
under `docs/implementation/`, and the code cited in §2.

External references consulted for patterns (no implementation copied):
NIST SP 800-162, *Guide to Attribute Based Access Control*;
NIST SP 800-178, *A Comparison of Attribute Based Access Control
and Role Based Access Control*; NIST RBAC project page and INCITS
359 (RBAC model); Microsoft Entra Privileged Identity Management
documentation (eligible vs active assignment, just-in-time
activation); SAP Help Portal (organizational management concepts);
Odoo documentation (access rights / record rules patterns); ERPNext
documentation (Permission Manager patterns); van der Aalst et al.,
*Workflow Patterns* (2003) and subsequent pattern catalogue work
(sequential/parallel routing, quorum, escalation patterns); IETF
RFC 7644 (SCIM peripheral to effective-dated assignment concepts).
URLs for NIST/Entra sources were verified reachable during this
discovery; ERP/workflow-pattern sources are cited as pattern
references by title/publisher rather than as verified deep links.

*Conceptual models in §§4–19 are proposals. Nothing described there
exists in code except where §2 explicitly says so.*
*End of proposal. No code was changed in producing this document.*

