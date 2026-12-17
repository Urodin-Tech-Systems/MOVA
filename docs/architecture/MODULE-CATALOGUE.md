# MOVA Module Catalogue

**Status:** Approved target catalogue (Architecture v2.1, 2026-12-13).
**Authority:** `MOVA_Enterprise_System_Architecture_v2.1.md` Sections 3-5; ADR-035, ADR-036.
**Current implementation state:** Only Platform Core capabilities listed as
*Implemented/verified* in Architecture v2.1 Section 12 exist in code at baseline
`8dea00c` (updated: D1 merged PR #17 `ea3dd7e`; D2 unit scopes/role
administration implemented and verified locally 2026-12-14, merge pending).
Every business module below is **planned**, not implemented.

This catalogue is the single detailed module list for MOVA. The architecture
document summarises it; it does not duplicate it. A *commercially activatable
module* is distinct from an *internal capability* (a subdomain/feature inside
a module) and from an *integration* (an external adapter). Internal
capabilities are never sold or activated independently.

## 1. Product groups

Seven named groups: **Platform Core (mandatory, not optional)** plus six
optional business groups. Groups are navigation/commercial groupings, not
code modules and not deployable services.

| Group | Activation |
|---|---|
| Platform Core | Mandatory. Cannot be disabled. |
| People & Workforce | Optional modules, each dependency-checked |
| Projects & Programmes | Optional |
| Procurement & Supply | Optional |
| Finance & Accounting | Optional; its *foundations* arrive early (Roadmap) |
| Resources & Logistics | Optional |
| Governance & Performance | Optional; shared reporting foundations are Platform Core |

## 2. Control levels (ADR-035)

| Level | Controlled by | Meaning |
|---|---|---|
| Platform availability | UTS | Module/version is released and available in the product |
| Tenant entitlement | Commercial agreement / deployment licence | This tenant may use it |
| Organisation activation | Authorised org administrator | This organisation actually uses it (dependencies + policy checked) |

Entitlement, activation, configuration, permissions and technical
availability are separate facts. Activation is **not** authorisation: a user
still needs an action permission and an in-scope assignment (ADR-029).

## 3. Activatable modules

| Code | Module | Group | Purpose (owns) | Depends on | Activation |
|---|---|---|---|---|---|
| `platform_core` | Platform Core | Platform Core | Tenant/org administration, identity, hierarchy/assignments, roles/scopes/authority, workflow infrastructure, configuration governance, documents/evidence infrastructure, notifications, audit/events, module controls, shared reporting/reference foundations | - | **Mandatory, cannot be disabled** |
| `people_operations` | People Operations | People & Workforce | People directory, employment records, engagements | Platform Core | Tenant entitlement + org activation |
| `leave_absence` | Leave & Absence | People & Workforce | Leave requests/approvals, absence records, balances | People Operations, Workflow (Core) | Tenant entitlement + org activation |
| `timesheets` | Timesheets & Effort Allocation | People & Workforce | Approved effort vs projects/grants/activities/work orders/cost centres; periods, time codes, locking (ADR-036) | People Operations, Projects & Grants (or configured effort dimensions), Workflow; integrates Leave | Tenant entitlement + org activation |
| `payroll` | Payroll Management | People & Workforce | Compensation, salary structures, calculations, runs, payslips; posts to Finance via Finance services only | People Operations, Finance foundations | Tenant entitlement + org activation; **future** |
| `projects_grants` | Projects & Grants | Projects & Programmes | Projects, grants, funding sources/awards, budgets/allocations, activities, work orders, milestones, donor reporting | Platform Core; Finance for budget/commitment control | Tenant entitlement + org activation |
| `procurement` | Procurement & Supply | Procurement & Supply | Requisitions, planning, suppliers, RFQ/quotes/evaluation, POs, receipt/service acceptance, invoice matching | Platform Core; Finance foundations for commitments/payments | Tenant entitlement + org activation |
| `finance` | Finance & Accounting | Finance & Accounting | Budget control/commitments, cash/bank/mobile money, payables/receivables, advances/liquidation, claims, GL/double-entry, reconciliation, close, management accounts | Platform Core | Tenant entitlement + org activation; foundations early, full suite phased |
| `inventory` | Inventory & Stores | Resources & Logistics | Items, warehouses/stores, stock movements/valuation, counts, transfers | Platform Core; Procurement receipt events (optional feed) | Tenant entitlement + org activation |
| `assets` | Asset Management | Resources & Logistics | Asset register, custody, maintenance lifecycle, verification, disposal | Platform Core | Tenant entitlement + org activation |
| `fleet` | Fleet & Logistics | Resources & Logistics | Vehicles, trips, drivers, **fuel (capability, not a module)**, maintenance, dispatch/distribution | Platform Core, People Operations (drivers) | Tenant entitlement + org activation |
| `travel` | Travel & Accommodation | Resources & Logistics | Travel authorisations, itineraries, bookings, settlements; advances/claims owned financially by Finance | People Operations, Finance (advances) | Tenant entitlement + org activation |
| `governance` | Governance, Compliance & Performance | Governance & Performance | Risk/control registers, SoD oversight, contract oversight, policy/document registers, management dashboards | Platform Core; consumes domain events | Tenant entitlement + org activation |

Notes:

- **Fuel management is a Fleet capability**, not an independently sold module.
- Payroll is **not** a prerequisite for People Operations or Timesheets.
- Timesheets is **not** a prerequisite for Payroll activation, but Payroll
  consumes approved timesheet input *where configured*.
- Procurement receipt/service acceptance records are owned by Procurement;
  accepted goods receipts publish events that Inventory consumes to create
  stock movements. Neither writes the other's tables (ADR-036).
- Staff advances/claims originating in People/Travel have their financial
  treatment (disbursement, liquidation posting, settlement) owned by Finance.

## 4. Internal capabilities (not independently activatable)

Examples: fuel within Fleet; three-way matching within Procurement;
depreciation parameters within Assets (posting owned by Finance); payslip
rendering within Payroll; donor-report templates within Projects & Grants;
document metadata/versioning within Platform Core. Capabilities ship with
their owning module and are configured within it.

## 5. Activation lifecycle

```mermaid
stateDiagram-v2
    [*] --> Available : UTS releases module version
    Available --> Entitled : tenant licence / deployment entitlement
    Entitled --> Activated : org admin activates (dependencies + policy OK)
    Activated --> Configured : org configuration published
    Configured --> Suspended : entitlement lapse or admin suspension
    Suspended --> Activated : re-entitled / re-activated
    Activated --> Deactivated : org deactivates
    Deactivated --> Activated : re-activation (history intact)
```

Rules (ADR-035):

1. Activation MUST fail if a dependency is not entitled **and** activated for
   that organisation (or an explicit, policy-defined substitute dimension is
   configured - recorded as an ADR-level exception, never silent).
2. Deactivation/suspension MUST NOT delete or hide historical transactions.
   Records remain readable/reportable subject to permissions; new
   transactions in the module are blocked.
3. Module-specific permissions and navigation appear only for activated
   modules; hiding navigation is presentation - the API enforces
   entitlement + activation + permission server-side.
4. Module versions are compatibility-checked against Platform Core and
   dependency versions before activation. No customer-specific forks.
5. Shared services (workflow, audit, documents, notifications, reporting
   foundations) live in Platform Core and serve all modules; they are not
   owned by any business module.

## 6. Ownership summary

Full domain ownership matrix: Architecture v2.1 Section 5 / ADR-036. No module
writes another module's private tables; integration is via application
services and domain events with stable IDs, idempotency keys and correlation
IDs.
