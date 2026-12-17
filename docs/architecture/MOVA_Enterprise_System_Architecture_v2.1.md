# MOVA Enterprise System Architecture

**Management & Operations Value Application (MOVA) - Urodin Tech Systems**

| Control | Value |
|---|---|
| Document ID | UTS-MOVA-ARCH-002 |
| Version | **2.1** |
| Date | 13 December 2026 |
| Status | **Current authoritative architecture.** Supersedes v2.0 where this version explicitly differs; v2.0 is preserved unchanged as the historical baseline (`MOVA_Enterprise_System_Architecture_v2.0.md`). |
| Inputs reconciled | Architecture v2.0; `proposals/organizational-authority-and-workflow-model.md` (accepted via ADR-028 to ADR-034, with corrections recorded there); approved module strategy (Timesheets, Payroll, Projects & Grants as first-class domains) |
| Companion | `MODULE-CATALOGUE.md` (the single detailed module catalogue); ADR-035, ADR-036 |

MUST = mandatory constraint (deviation requires an approved ADR).
SHOULD = preferred approach (deviation requires a documented reason).
MAY = optional. The original Architecture `.docx` and Product Portfolio PDF
are not in this workspace; the Markdown documents above are the working
authority. No claim is made to have reviewed absent documents.

---

## 1. System definition and product boundaries

MOVA is a **configurable, modular, multi-tenant and multi-organisation
enterprise operations platform connecting people, organisational authority,
projects, procurement, resources, finance, workflows, evidence and management
information** - commercially practical for Malawi and regional NGOs,
companies, institutions and multi-site operations.

MOVA is **not**: a basic request-form application; a set of disconnected CRUD
modules; a replacement for every traditional ERP feature; a per-customer code
fork; an AI-agent platform (AI-agent capabilities remain excluded, ADR-013);
or UTS Smart POS / any other UTS product (v2.0 portfolio boundary retained).

Target outcomes (retained from v2.0 Sections 1-2): organisational independence
via configuration; financial integrity with immutable posted history; physical
accountability (stock, assets, custody); field/offline continuity with server
authority; deployment flexibility (four models, ADR-002); auditability of
every privileged action.

## 2. Architectural principles

Retained from v2.0 Section 2 and tightened by this version:

1. **Modular monolith first** (ADR-001). One deployable backend; explicit
   domain boundaries; services extracted only with evidence + ADR.
2. **Tenant is the commercial and security boundary**; organisations live
   inside a tenant. Every tenant-owned record carries immutable `tenant_id`;
   organisation-scoped records also carry `organization_id`.
3. **Configuration before hard-coding.** Rates, thresholds, workflows, forms,
   authority and module activation are versioned data - governed per Section 9.
4. **Domain ownership.** Each domain owns its records; others reference stable
   IDs and consume published services/events. **No module writes another
   module's private tables** (Section 5).
5. **Lifecycle integrity.** Draft, submitted, approved, committed, received,
   posted, settled, liquidated and closed are distinct states. **Approval is
   not payment, receipt, stock issue or asset assignment** (Section 6).
6. **Immutable history.** Posted finance/stock events are corrected by
   reversal/adjustment. Configuration changes never rewrite transactions.
7. **Deny by default.** Permissions enforced server-side on APIs, exports,
   downloads, jobs and sync. Tenant context derives only from verified
   identity/membership, never client-supplied values.
8. **Offline-safe by design** (ADR-004/005): client ID, idempotency key,
   device ID and expected version on command envelopes; no last-write-wins for
   money, approvals, stock balances or custody.
9. **Evidence-led delivery.** Planned, implemented, tested and verified are
   distinct claims (see `docs/README.md` status vocabulary).

## 3. Product groups and module catalogue

Seven product-facing groups - **Platform Core (mandatory)** plus six optional
business groups. Groups are navigation/commercial groupings, not code modules
or deployable services. The detailed catalogue (module codes, purpose,
dependencies, activation type, internal capabilities) is maintained **only**
in `MODULE-CATALOGUE.md`; in summary:

| Group | Activatable modules |
|---|---|
| A. Platform Core (mandatory, cannot be disabled) | Tenant/org administration; identity & access; organisational hierarchy & assignments; roles/permissions/scopes/authority; workflow & approval infrastructure; configuration governance; documents/evidence infrastructure; notifications; audit/event infrastructure; module catalogue & entitlement controls; shared reporting/reference foundations |
| B. People & Workforce | People Operations; Leave & Absence; **Timesheets & Effort Allocation**; **Payroll Management** |
| C. Projects & Programmes | **Projects & Grants** (projects, funding, budgets/allocations, activities, work orders, milestones, donor reporting) |
| D. Procurement & Supply | Procurement & Supply (requisitions, suppliers, RFQ/evaluation, POs, receipt/service acceptance, invoice matching) |
| E. Finance & Accounting | Finance & Accounting (budget control, cash/bank/mobile money, AP/AR, advances/liquidation, claims, GL, reconciliation, close) |
| F. Resources & Logistics | Inventory & Stores; Assets; Fleet & Logistics (fuel is a Fleet capability); Travel & Accommodation |
| G. Governance & Performance | Governance, Compliance & Performance (risk/control registers, contract oversight, policy registers, dashboards) |

A commercially activatable **module** is distinguished from an **internal
capability** (e.g. fuel inside Fleet; matching inside Procurement) and from an
**integration** (external adapter). Capabilities are not sold or activated
separately.

### 3.1 Three control levels and activation lifecycle (ADR-035)

1. **Platform availability** (UTS releases a module version);
2. **Tenant entitlement** (commercial/deployment licence grants use);
3. **Organisation activation** (authorised org admin activates entitled
   modules for that organisation, after dependency/policy checks).

Tenant entitlement, organisation activation, configuration, permissions and
technical availability are distinct facts - not a Boolean feature-flag
system. Enforce all three server-side; module activation never substitutes
for authorization. Full lifecycle and rules: `MODULE-CATALOGUE.md` Section 5.
Deactivation blocks new transactions but MUST NOT delete historical records;
historical read/reporting access is retained.

```mermaid
flowchart LR
    P[UTS releases module - platform availability] --> T[Tenant entitled - commercial licence]
    T --> O[Organisation activates - dependencies checked]
    O --> C[Configured + permissions granted]
    C --> S[Suspended / Deactivated - new txns blocked, history kept]
    S --> O
```

## 4. Application, deployment and data foundations

Retained from v2.0 without material change; summarised so this version is
usable standalone:

- **Stack (ADR-012):** Next.js/React/TypeScript/Tailwind (PWA-ready)
  frontend; Python/Django/DRF backend; PostgreSQL; Redis/durable workers only
  when justified (not Foundation 0.1); Docker/OCI; Ubuntu/Linux production
  target; Windows 11 + PowerShell primary development, WSL2 supporting only;
  no Windows-only assumptions in production code.
- **Deployment (ADR-002):** four models (centralised multi-tenant SaaS
  default; dedicated hosted; customer-hosted/on-premises; hybrid/edge) share
  one signed release; no customer code forks.
- **Tenant isolation (ADR-003/015):** application authorization + DB
  constraints + PostgreSQL RLS together; RLS is defence in depth.
  Transaction-scoped tenant context, reset safely with pooling; `mova_migrator`
  owns schema, `mova_app` (NOBYPASSRLS) is runtime. Unit-level RLS is
  **deferred** as an accepted risk (ADR-029).
- **Data rules (v2.0 Section 18):** UUID IDs; Decimal money (never float); UTC
  timestamps with business timezone/accounting date retained; effective-dated
  versioned configuration; explicit states; retire referred master data rather
  than deleting; transactional outbox with idempotent consumers; append-only
  audit.
- **Offline (ADR-004/005, v2.0 Section 17):** durable outbox,
  server-authoritative sync, domain-specific conflicts; payments/postings
  never completed offline.
- **Security (v2.0 Section 20):** deny-by-default on every path incl.
  jobs/exports/downloads/sync; tenant context from verified membership only;
  no secrets in repo; support access scoped, expiring and audited.

## 5. Domain ownership and cross-module integration (ADR-036)

### 5.1 Ownership matrix

| Domain (owner) | Authoritatively owns |
|---|---|
| Platform Core | Tenant/organisation identity, hierarchy (units/placements/relationships), unit assignments & reporting lines, roles/permissions/scopes, approval authority, workflow definitions/execution infrastructure, configuration governance, audit, events/outbox, documents/evidence infrastructure, notifications, module catalogue/entitlements |
| People & Workforce | People directory & employment records, leave/absence records, **timesheet & effort records**, **payroll records & runs** (if activated) |
| Projects & Programmes | Projects, grants, funding sources/awards, project budgets/allocations, activities, work orders, milestones |
| Procurement & Supply | Requisitions, sourcing/RFQ/evaluation, supplier lifecycle records, POs, goods-receipt & service-acceptance records, invoice-matching state |
| Inventory (Resources) | Stock items, warehouses/stores, stock movements & valuation |
| Assets (Resources) | Asset register, custody history, maintenance/verification/disposal lifecycle |
| Fleet (Resources) | Vehicles, trips, fuel, fleet maintenance |
| Travel (Resources) | Travel authorisations, itineraries, bookings, trip settlements (financial posting via Finance) |
| Finance & Accounting | Chart of accounts, financial budget-control records, journals/GL, cash/bank/mobile-money records, payables/receivables, advances/imprests & liquidation (financial treatment), expense-claim financial treatment, payments, reconciliations, period close |
| Governance & Performance | Risk/control registers, contract oversight register, policy registers, management dashboards (consuming events/read models) |

Budget has two faces, deliberately: Projects owns *project/grant budget
structure and allocation*; Finance owns the *financial control record*
(reservations, commitments, actuals against GL). They are linked by stable
IDs and events - neither edits the other's tables.

### 5.2 Integration rules

- Cross-domain references use **stable IDs**; cross-domain effects use
  **application services and domain events** (transactional outbox, ADR-011)
  with schema version, tenant/organisation, aggregate ID/version, correlation
  ID and idempotency keys. Consumers are idempotent; a consumer MUST NOT
  silently mutate the originating record.
- Operational domains MUST NOT write GL (or any other domain's private)
  tables. Finance receives validated posting requests/events through its
  application services; Payroll likewise posts journals only via Finance.
- **No direct private-table writes between modules**, in either direction.
  Shared-kernel code stays small.

### 5.3 Key integration flows

```mermaid
flowchart LR
    PO[People and Employment] --> LV[Leave and Absence]
    LV --> TS[Timesheets and Effort]
    PG[Projects and Grants] --> WO[Work Orders]
    WO --> TS
    TS -->|approved effort snapshot| PAY[Payroll]
    TS -->|project costing| FIN[Finance]
    PAY -->|payroll journal request| FIN
    PROC[Procurement] -->|accepted receipt event| INV[Inventory]
    PROC -->|matched invoice| FIN
    TRV[Travel] -->|advance / claim| FIN
    FIN --> REP[Management and donor reporting]
    PG --> REP
```

1. **People -> Leave -> Timesheets -> Payroll -> Finance.** Leave approvals
   feed timesheet validation; approved timesheets are authoritative effort
   records (not payroll transactions or GL postings) and MAY feed Payroll
   input and project costing via events/snapshots.
2. **Projects & Grants -> Work Orders -> Timesheets -> Project Costing/Finance.**
3. **Procurement -> Inventory/Receipt -> Supplier Invoice -> Finance.**
4. **Travel -> Fleet/Resources -> Advances/Claims -> Finance.**
5. **Assets -> People/Sites/Projects** custody and maintenance references.
6. **Approved operational events -> management reporting** (read models;
   accounting statements use posted ledger data only).

## 6. Workflow and financial lifecycles

### 6.1 Workflow engine (Platform Core infrastructure; ADR-032)

The shared workflow engine is Platform Core infrastructure reused by all
domains. It MUST support: sequential and parallel approvals; conditional
routing by amount, category, project, site, department and cost centre;
dynamic approver resolution; approval groups/quorum; acting appointments and
governed delegation (Section 7.4); reassignment within policy; escalation,
reminders and SLA; approve / reject / return-for-correction / resubmit /
cancel / withdraw; **immutable published versions**; per-transaction workflow
and approval-assignment **snapshots**; simulation/validation before
publication. No fixed universal route exists - organisation policy +
transaction attributes determine routing. Definitions arrive before execution:
execution ships with its first consuming operational domain and a durable
worker (ADR-020 remains the blocking decision for timers/escalation, not for
definitions).

### 6.2 Seven distinct acts (never conflated)

1. Operational approval
2. Financial review/clearance
3. Final approval authority (where required)
4. Commitment or reservation
5. Procurement/operational processing
6. Payment execution
7. Reconciliation and closure

**Approval is not payment**, and implies neither receipt, service acceptance,
stock issue nor asset assignment. Each domain performs its own validated
transition (v2.0 Section 7 retained).

### 6.3 Procure-to-pay path (v2.0 Section 9 retained, summarised)

Requisition -> budget validation/reservation -> sourcing (direct/RFQ/tender/
framework/emergency route) -> supplier due diligence -> quotation evaluation
and award -> PO/contract -> goods receipt & inspection **or** service
acceptance -> supplier invoice capture and configurable matching (three-way
for goods; PO/contract-service confirmation-invoice for services) ->
payment approval -> payment execution -> reconciliation -> PO/contract
closure. Permitted exceptions, each an explicit recorded state - never an
implicit shortcut: deposits and supplier advances (payment before receipt,
applied later), partial delivery, partial payments, milestone payments,
invoice-before-receipt (held pending match), emergency procurement with
post-event review. Finance postings occur only via Finance services
(ADR-006/008).

## 7. Organisational authority model (ADR-028 to ADR-031, ADR-033)

Reconciled from the discovery proposal (see its reconciliation header).
Conceptual separations preserved: structure/hierarchy; effective-dated
placements and typed relationships; user-to-unit assignments; reporting
lines; role bundles and action permissions; scope and per-permission
inheritance; approval authority; delegation; acting appointments; workflow
definitions/execution; configuration governance.

### 7.1 Structure (ADR-028)

One structural containment tree per organisation (effective-dated
`UnitPlacement`s; exactly one open placement per unit) **plus** separate
typed, non-hierarchical `UnitRelationship`s (supports/operates/serves/hosts/
funded_by/administratively_attached_to, etc.). Unit **types** are
organisation-extensible data seeded from a platform catalogue, with capability
flags; behaviour keys off flags/codes, never labels. `Site` (and later
warehouse) remain operational domain records linked via `home_unit` - not
duplicated as units. Cost centres may be modelled in v1 as units of a
cost-centre type linked by relationship; **projects are a first-class domain**
(Section 8.3), not a permanent unit type - the proposal's interim `project`
unit type is a scoping bridge only until Projects & Grants lands, and project
structures MUST NOT duplicate the organisation hierarchy. Moves are
effective-dated; merge/split retires units, never deletes history.

### 7.2 Hierarchy traversal (ADR-033)

**Decision: effective-dated placements are the sole source of truth;
traversal uses recursive CTEs over placements in D1, with no closure table.**
Rationale (actual schema/queries): placements are effective-dated, so an
"as-at date" ancestor/descendant answer is natural for a CTE filtered by
validity but requires period-aware closure rows (and rebuilds on backdated
placements) for a closure table; expected Phase-1 trees are tens-to-hundreds
of units per organisation, well within indexed recursive-CTE performance;
a closure table adds drift risk and transactional maintenance on every move
for no demonstrated need. Cycle safety and concurrent opposing-move
protection come from service-layer checks plus a DB trigger and subtree row
locking in deterministic order (D1 plan), not from the traversal method.
**Revisit trigger:** a closure table (derived, rebuildable - never source of
truth) is adopted if measured unit counts/depth or per-request scope-check
latency (D2) makes CTEs insufficient; revisited with evidence, not by habit.

```mermaid
flowchart TB
    ORG[Organization] --> L[Legal entity unit]
    L --> R[Region]
    R --> D[District]
    D --> S[Site unit]
    S --> SITE[Site record - home_unit link]
    L --> DEP[Department]
    DEP -. functionally responsible .-> DEP2[Other department]
```

### 7.3 Assignments, reporting, roles, scopes (ADR-028/029)

- **Gates unchanged:** active user -> tenant membership -> organisation
  membership. Beneath them, **effective-dated `UnitAssignment`s** (member,
  manager, deputy/acting manager, functional/operational lead) - many
  concurrent per user; at most one *primary* manager per unit at any instant.
  **`ReportingLine`s** (person-to-person, solid/dotted, unit-context) are
  routing inputs only - they MUST NEVER feed permission evaluation. Job
  titles never grant access.
- **Roles stay permission bundles** over the platform-owned, code-seeded
  action catalogue (customers compose bundles; they cannot invent permission
  codes). Role hierarchies that silently inherit bundles are rejected.
- **Scope (ADR-029):** generalised `AccessScope` (tenant / organisation /
  unit / self) with **per-permission inheritance policy** declared in the code
  registry (`none` default; `read`; `manage`). No inheritance crosses
  tenant/organisation boundaries, enters a `sensitive_boundary` subtree for
  sensitive permissions, or confers financial/HR approval (authority is a
  separate grant, Section 7.4). RLS remains tenant/organisation-level defence
  in depth; unit-level RLS deferred as accepted risk with this revisit trigger.

### 7.4 Approval authority, delegation, acting (ADR-030/031) - security boundary

- **Approval authority is a separate governed assignment** (holder, typed
  scope, transaction types/categories, Decimal limit + currency, effective
  period, delegability) - not a role, not a job title. Insufficient limit
  escalates by amount band; it never auto-approves and never silently
  converts currency.
- **Delegation is redesigned before any delegation API exists (ADR-030).**
  The legacy evaluation grants the delegate the *entire source role bundle*
  (verified in `authorization/services.py`; dormant - no legacy delegation
  route in `api/urls.py`). That semantics is **prohibited**: delegation MUST be
  subset-only (permissions and scope narrowed, never widened), capped by the
  delegator's own authority, acceptance-aware, time-bounded, non-redelegable
  in v1, and void if its source lapses. The redesigned `DelegationGrant`
  APIs (D3.5) were introduced only after the D3.1-D3.4 evaluator, governance
  and audit hardening; the legacy path remains preserved pending controlled
  conversion and retirement. No unsafe interim implementation.
- Acting appointments are `UnitAssignment`s (acting/deputy manager) plus,
  separately and explicitly, any capped authority delegation - nothing is
  inherited from an absent manager's title or bundle. Audit records both the
  actor and the principal (acting-as/delegation context, proposal gap G7;
  legacy-path attribution implemented in D3.2, DelegationGrant evaluator
  integration and grant attribution in D3.4; DelegationGrant lifecycle APIs
  and administration UI in D3.5; legacy conversion and retirement
  outstanding - see ADR-030 implementation notes).

## 8. People, Projects, Timesheets, Payroll and Finance boundaries (ADR-036)

### 8.1 People & Workforce

People Operations owns people/employment records. Leave & Absence owns leave
requests, approvals and balances. Staff advances/claims may originate here
(or in Travel), but Finance owns their financial treatment.

### 8.2 Timesheets & Effort Allocation (approved future module)

A first-class domain, designed now, **implemented only after** its People,
Projects, authority and workflow dependencies mature (Roadmap). It captures
approved work effort against projects, grants, activities, work orders, cost
centres and other configured dimensions - not mere attendance. Required
design: configurable daily/weekly/other periods; multiple allocations;
standard hours and configurable time codes (overtime, training, field work,
leave integration); work-order/project assignment validation; configurable
normal-hours and allocation rules (**100% allocation is NOT universally
required** - indirect/administrative/unallocated time is configurable);
supervisor and project-manager approvals; period locking with immutable
approved snapshots; project costing, donor reporting and optional payroll
input; mobile-first, offline-tolerant draft capture. An approved timesheet
is the authoritative record of approved effort - **not** a payroll
transaction and **not** a GL posting.

### 8.3 Projects & Grants (first-class domain)

Projects, grants, programmes, activities, work orders, funding sources and
budgets are connected first-class records supporting multiple projects across
departments/sites, multiple funders with restrictions, assignments, work-order
allocation, budget ownership/cost attribution, timesheet/procurement/expense
attribution, effective dates/history and controlled closure. Projects do NOT
duplicate the organisation hierarchy: typed relationships to organisational
units, people, sites and financial dimensions instead. Funding restrictions
follow linked transactions; reallocation is an authorised transaction, not a
label edit (v2.0 Section 12 retained).

### 8.4 Payroll Management (approved future module)

A distinct, separately activatable future domain - **not a current
implementation target, not a prerequisite for People Operations or
Timesheets, and built only after its dependencies mature**. Boundaries:
effective-dated compensation/salary structures and pay grades; allowances and
deductions; approved overtime/timesheet/leave inputs; preparation,
calculation, review and approval; immutable runs; payslips/reports;
**payroll journals/handoffs into Finance via Finance application services**
(Payroll never writes GL tables; Finance owns accounting and payment
consequences); payment instructions/reconciliation through Finance.
Lifecycle states are distinct: calculated != approved != posted != paid.
MOVA is **not** a statutory payroll authority for every country:
jurisdiction-specific tax/pension/employment rules require specialist
validation and maintained *jurisdiction configuration* - Malawi rules MUST
NOT be hard-coded into the shared platform core.

### 8.5 Finance & Accounting

Retained from v2.0 Section 8: balanced double-entry (ADR-006), immutable
posted journals corrected by reversal, budget lifecycle with
reservations/commitments that never double-count, first-class
advances/imprests and liquidation (ADR-007), flexible payment/receipt
sequencing (ADR-008), reconciliation (bank/cash/mobile money/supplier/
advance/stock-to-ledger) and controlled period close. Operational domains
publish validated posting requests/events; Finance validates and posts.
**Finance foundations arrive early enough to support operational processes;
the full accounting suite does not block earlier workflow delivery**
(Roadmap Section 9).

## 9. Configuration governance (ADR-034)

Three tiers (proposal model, adopted; discharges open ADR-025 intent):

| Tier | Changes | Control |
|---|---|---|
| T1 - immediate, audited | Renames/descriptions; add unit; non-sensitive assignments; revoke/suspend anything; retire drafts | Authorised permission; audit + outbox |
| T2 - maker-checker publication | Sensitive role bundles; approval-authority grants/limit rises; workflow publish/activate; monetary delegation approval; inheritance widening; `sensitive_boundary` changes; large-subtree moves; module activation changes with financial effect | Maker != checker; reason REQUIRED; impact preview; effective date; optimistic locking (no last-write-wins) |
| T3 - platform code only | New permission codes; inheritance-policy semantics; evaluator/security rules | Platform release + migration + tests |

Revocations/withdrawals always stay T1-immediate - governance never delays
withdrawing access. No tier may silently rewrite existing transaction
history: snapshots (Section 6.1) bind in-flight and historical transactions
to the versions that governed them (v2.0 Section 5.4 retained).

## 10. Security and isolation implications

Extended chain (proposal Section 13 adopted): identity -> active account ->
tenant membership -> organisation membership -> role/permission -> **scope
covers target** -> resource relationship -> workflow assignment ->
authority/limits -> policy/SoD -> allow/deny **with reason code**.
Evaluation is per-request against the database (revocation/expiry effective
immediately); jobs, exports, downloads and sync re-evaluate server-side -
cached/offline rights are never trusted. Module activation gates
*availability*; permission + scope + authority gate *action*.
Tenant-isolation and security invariants remain release-blocking; frontend
hiding is presentation only.

## 11. API and integration foundations

Retained (v2.0 Section 19): versioned `/api/v1` REST; OpenAPI in CI;
idempotency keys on critical commands; explicit state-transition endpoints
(no free status PATCH); signed webhooks; domain events via transactional
outbox. Provider adapters (bank/mobile-money statements, email/SMS, IdPs,
MRA EIS and others) remain optional, verified-before-claimed, and never
assumed present for every customer.

## 12. Current implementation status vs target architecture

Verified at baseline `8dea00c` (2026-12-13) by code inspection against
`PROJECT_STATUS.md`/`IMPLEMENTATION_LOG.md`; see those documents for evidence.
Nothing below the line is implemented merely because it is specified here.

| Capability | Status |
|---|---|
| Tenant/org foundations, RLS (mova_app/migrator), server-verified context, session auth | **Implemented & verified** (Foundation 0.1, Increment 1.1; CI green) |
| Deny-by-default authorization: code-seeded permission catalogue, Role/RolePermission/RoleAssignment/AccessScope (tenant/org/self), anti-escalation grant rule, reason-coded decisions | **Implemented & verified** (Increment 1.1) |
| Organisation profile management (`GET/PATCH /api/v1/organization/profile`, audit+outbox) | **Implemented & verified** (Increment 1.2 Slice C, PR #13) |
| Minimal `Site` probe (name/code/status, create/list) | **Implemented (probe only)** - no address, no `home_unit`; not a site-management feature |
| `Delegation` evaluation (whole-bundle semantics) | **Partial & defective** - dormant (no API route); preserved pending ADR-030 conversion/retirement; superseded for new grants by `DelegationGrant` (D3.3-D3.5) |
| Legacy membership `role` strings; inert `include_descendants` | **Partial/legacy** - frozen display data; must not be read for new authorization |
| Organisational units, placements, relationships, UnitAssignment, ReportingLine | **Implemented & verified** (Increment 1.2-D1, PR #17) |
| Unit scopes, per-permission inheritance, sensitive boundaries, role administration, Tier-2 governance, effective-access inspection | **Implemented & verified locally** (Increment 1.2-D2, 2026-12-14; merge pending at time of writing) |
| ApprovalAuthority, constrained delegation, workflow (definitions or execution) | **Partial** - `DelegationGrant` lifecycle (subset, acceptance, Tier-2 for sensitive, expiry) implemented in D3.5; monetary caps/ApprovalAuthority (ADR-031), workflow execution and legacy conversion/retirement outstanding. Legacy delegation evaluation (ADR-030) remains, tagged in D2 effective-access output |
| Module catalogue/entitlement/activation machinery | **Not implemented** - ADR-035 accepted; target design only |
| Timesheets, Payroll, Projects & Grants, Procurement, Inventory, Finance/GL, Assets, Fleet, Travel, Governance modules | **Not implemented** - planned domains (Sections 5, 8) |
| Offline sync, durable workers, SSO, object storage, production deployment | **Not implemented** - foundations/boundaries only (ADR-004/014/019/020/026/027 open) |

## 13. Implementation sequencing (summary)

Full sequencing, dependencies and gates: `docs/implementation/ROADMAP.md`.
Next implementation is **Increment 1.2-D3 - Approval authority + safe
delegation** (D1 merged PR #17; D2 implemented locally 2026-12-14, merge
pending). Order: Platform Core completion (structure -> scopes/roles ->
authority/delegation -> workflow definitions/configuration governance) ->
executable workflows proven through a first real domain
(requests/procurement, with Finance foundations, **not** depending on
unfinished Payroll/Timesheets) -> operational/financial domains (Procurement,
Inventory, Finance foundations, Projects & Grants, People, Leave, Timesheets,
Travel/Fleet/Assets/Logistics, Payroll last, then Governance/reporting/
integrations). Timesheets is designed now, built after its dependencies
mature; Payroll is a future domain.

## 14. Out of scope and deferred

Out of scope for this architecture: AI agents (ADR-013); retail POS;
statutory payroll/tax authority claims; generic ABAC/XACML engine (deferred -
typed attribute checks inside domain services instead); visual BPMN designer;
microservices (ADR-001); unit-level RLS (ADR-029 revisit trigger); closure
table (ADR-033 revisit trigger); re-delegation chains; scope-exclusion UI;
controlled in-flight workflow migration tooling. Each deferral names its
revisit trigger in its ADR or the proposal reconciliation - none blocks D1.

## 15. ADR index (this version)

| ADR | Decision | Status |
|---|---|---|
| ADR-028 | Organisational structure & typed relationships | Accepted (v2.1) |
| ADR-029 | Unit scopes, inheritance & RLS boundary | Accepted (v2.1) |
| ADR-030 | Delegation redesign; whole-role delegation prohibited | Accepted (v2.1) - **blocks any delegation API** |
| ADR-031 | Approval authority as a separate governed assignment | Accepted (v2.1) |
| ADR-032 | Workflow definitions, immutable publication, transaction snapshots | Accepted (v2.1) |
| ADR-033 | Hierarchy traversal: placements + recursive CTE; closure table deferred with trigger | Accepted (v2.1) |
| ADR-034 | Configuration governance tiers & publication (discharges ADR-025 intent) | Accepted (v2.1); ADR-025 superseded - see register |
| ADR-035 | Module catalogue, tenant entitlements, organisation activation, dependencies | Accepted (v2.1) |
| ADR-036 | People/Timesheets/Payroll/Projects/Finance ownership & integration boundaries | Accepted (v2.1) |

ADR-001 to ADR-013 (v2.0 Section 32) remain accepted and authoritative;
ADR-014 to ADR-027 remain as recorded in `docs/decisions/ADR-REGISTER.md`.

## Appendix A - Core transaction states (additions to v2.0 Appendix A)

| Object | Lifecycle |
|---|---|
| Timesheet period | Draft -> Submitted -> Supervisor review -> Project-manager review (where configured) -> Approved (locked snapshot) / Returned -> Locked; corrections by amendment/reversal policy, never silent edit |
| Payroll run | Prepared -> Calculated -> Reviewed -> Approved -> Posted to Finance (journal request) -> Paid via Finance -> Reconciled/Closed; calculated != approved != posted != paid |
| Project/grant | Draft -> Active (effective-dated) -> Suspended (where permitted) -> Closed (controlled closeout); funding restrictions follow transactions |
| Module activation | Available -> Entitled -> Activated -> Configured <-> Suspended/Deactivated (history retained) |

## Appendix B - Glossary additions

| Term | Meaning |
|---|---|
| Module | Commercially activatable, dependency-checked capability set (Catalogue) |
| Capability | Internal subdomain/feature of a module; not independently activatable |
| Entitlement | Tenant-level commercial/deployment permission to use a module |
| Approval authority | Personal, scoped, capped, effective-dated right to approve defined transaction types |
| Unit placement | Effective-dated structural containment edge (unit -> parent unit) |
| Effort allocation | Approved distribution of a person's time over configured dimensions |

## Appendix C - Change history

| Version | Date | Summary |
|---|---|---|
| 0.1 | August 2026 | Initial PRD/actor specifications (per v2.0) |
| 2.0 | 04 December 2026 | Consolidated architecture (preserved unchanged) |
| **2.1** | **13 December 2026** | Reconciled organisational-authority proposal into ADR-028..034 (incl. delegation prohibition, CTE-over-closure decision, config tiers); added governed module catalogue + 3-level entitlement/activation (ADR-035); formalised Timesheets, Payroll, Projects & Grants as first-class domains with ownership/integration boundaries (ADR-036); explicit approval != payment lifecycle; revised sequencing (D1 next; Payroll/Timesheets later). No implementation claimed beyond Section 12. |
