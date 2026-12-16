# Architecture Decision Register

Decisions already accepted in MOVA Architecture v2.0 are recorded here and are not reopened without a demonstrable technical reason. Implementation decisions still under investigation are listed as open.

## Accepted (from Architecture v2.0 §32)

| ADR | Decision | Status |
|---|---|---|
| ADR-001 | Modular monolith with explicit domain boundaries; no microservices initially. | Accepted |
| ADR-002 | Four deployment models; centralized multi-tenant SaaS default. | Accepted |
| ADR-003 | Tenant isolation in application and PostgreSQL RLS; all paths tested. | Accepted |
| ADR-004 | PWA offline workspace, durable outbox, server-authoritative sync. | Accepted |
| ADR-005 | Domain-specific conflict policies; no last-write-wins for finance/approval/stock/custody. | Accepted |
| ADR-006 | Double-entry finance; posted entries immutable, corrected by reversal. | Accepted |
| ADR-007 | Advance and liquidation lifecycle is first-class finance. | Accepted |
| ADR-008 | Procurement supports receipt-before-payment and approved prepayment/deposit. | Accepted |
| ADR-009 | Organization CMS controls rates, allowances, workflows, forms and configuration. | Accepted |
| ADR-010 | Asset custody, verification, maintenance and disposal lifecycle. | Accepted |
| ADR-011 | Transactional outbox and idempotent event consumers. | Accepted |
| ADR-012 | Next.js/React/TypeScript/Tailwind + Django/DRF + PostgreSQL baseline. | Accepted |
| ADR-013 | AI-agent capabilities excluded; secure APIs/events reserved for future integration. | Scope boundary |

## Open implementation decisions

| ADR | Topic | Current direction |
|---|---|---|
| ADR-014 | Authentication mechanism and token lifecycle | Not decided; foundation uses Django identity + membership only |
| ADR-015 | RLS implementation, DB roles and migration separation | Implemented as `mova_migrator` owner + `mova_app` runtime |
| ADR-016 | Custom user model and membership schema | Implemented: `identity.User`, `TenantMembership`, `OrganizationMembership` |
| ADR-017 | Python tooling and packaging | uv, ruff, pytest, Python 3.13, Django 5.2 LTS |
| ADR-018 | Frontend data/state and auth integration | App Router + server-side fetch; auth integration pending |
| ADR-019 | Object storage abstraction | Not implemented |
| ADR-020 | Background worker choice | Not implemented; boundary only |
| ADR-021 | API error contract and pagination | JSON error envelope; RFC 9457 evaluation pending |
| ADR-022 | ID and money/time representation | UUIDv7 helper; Decimal + UTC conventions |
| ADR-023 | Observability and correlation IDs | Structured JSON logs + request correlation ID |
| ADR-024 | Tenant provisioning and seed strategy | Management command for local/dev seeding |
| ADR-025 | Configuration versioning data model | **Superseded by ADR-034** (with ADR-028/032) in Architecture v2.1 |
| ADR-026 | Offline sync protocol | Phase 5 |
| ADR-027 | Container and deployment profiles | Compose development only |

## Accepted in Architecture v2.1 (2026-12-13)

| ADR | Decision | Status |
|---|---|---|
| [ADR-28](ADR-028.md) | Organisational structure and typed relationships | Accepted |
| [ADR-29](ADR-029.md) | Unit scopes, inheritance and RLS boundary | Accepted |
| [ADR-30](ADR-030.md) | Delegation redesign; whole-role delegation prohibited - blocks any delegation API | Accepted |
| [ADR-31](ADR-031.md) | Approval authority as a separate governed assignment | Accepted |
| [ADR-32](ADR-032.md) | Workflow definitions, immutable publication, transaction snapshots | Accepted |
| [ADR-33](ADR-033.md) | Hierarchy traversal: placements + recursive CTE; closure table deferred with trigger | Accepted |
| [ADR-34](ADR-034.md) | Configuration governance tiers and publication | Accepted |
| [ADR-35](ADR-035.md) | Module catalogue, tenant entitlements, organisation activation, dependencies | Accepted |
| [ADR-36](ADR-036.md) | Domain ownership/integration: People, Timesheets, Payroll, Projects, Finance | Accepted |

Individual ADR files for ADR-001 to ADR-027 are not recreated; the tables above remain their record. ADR-001 to ADR-013 remain authoritative (Architecture v2.0 Section 32 / v2.1 Section 15). ADR-020 (durable worker) remains open and blocks workflow execution timers/escalation, not definitions or D1.
