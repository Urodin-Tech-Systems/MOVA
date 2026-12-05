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
| ADR-025 | Configuration versioning data model | Phase 1 |
| ADR-026 | Offline sync protocol | Phase 5 |
| ADR-027 | Container and deployment profiles | Compose development only |
