# MOVA Implementation Roadmap

Derived from Architecture v2.0 §27. Only the current phase is approved for implementation.

| Phase | Scope | Exit condition | Status |
|---|---|---|---|
| 0 — Engineering foundation | Repo, CI, environment, coding standards, Next/Django skeleton, PostgreSQL, tenant context, migrations, observability, ADRs, security baseline | Fresh environment reproducible; CI and tenant-isolation foundation proven | **VERIFIED LOCALLY AND IN REMOTE CI** (Foundation 0.1; CI green since 2026-12-05, incl. run 47543533405 on 7318053) |
| 1 — Platform core | Tenant/org hierarchy, identity, permissions/scopes, org CMS, audit, documents, forms, workflow, notifications, entitlements | Customer configures organization, roles, policies, forms and approvals without code changes | **IN PROGRESS — Increment 1.1 verified locally and in remote CI** (identity, context, authorization, roles); Increment 1.2 Slice A merged (PR #1, `0d54cf6`); CI-1 CI foundation implemented on `chore/ci-foundation` (`35daa84`), locally verified, CI-1 follow-up merged (PR #10, `15764f9`); Increment 1.2 Slice B merged (PR #11, merge commit `8426f1c`, 2026-12-13); Slice C (organization profile management) merged (PR #13, implementation 73a9e03, merge commit 0708b1b, 2026-12-13) with required CI passing and browser screenshots captured in post-merge closeout. Remaining Increment 1.2 slices (organization hierarchy, departments/sites) and the rest of Phase 1 (audit viewer, documents, forms, workflow, notifications, entitlements) remain planned, not complete |
| 2 — Operational execution | Requests, finance request/commitment, procurement, suppliers, receipts, inventory, budget controls, cash/payment records | Procurement-to-stock and request lifecycles work | Planned |
| 3 — Finance integrity | Double-entry GL, AP/AR, advances, liquidation, refunds, reconciliation, close | Balanced, traceable financial outcomes | Planned |
| 4 — Enterprise resources | Assets, maintenance, workforce, travel, fleet, logistics, contracts, projects/grants | Cross-domain accountability and project/funder reporting | Planned |
| 5 — Field/offline/integrations | PWA offline workspace, sync protocol, conflicts, provider adapters | Offline flows pass tests; connectors reconcile safely | Planned |
| 6 — Intelligence and deployment breadth | Analytics, dedicated/customer-hosted/hybrid profiles, DR, SSO, enterprise operations | All deployment profiles meet acceptance | Planned |

## Foundation 0.1 milestones

| Milestone | Outcome |
|---|---|
| M0.1 | Repository and engineering governance |
| M0.2 | Reproducible development environment and Docker foundation |
| M0.3 | Next.js and Django application skeleton |
| M0.4 | PostgreSQL integration and migrations |
| M0.5 | Tenant and organization foundations |
| M0.6 | RLS and tenant-isolation tests |
| M0.7 | CI, quality checks and operational documentation |
