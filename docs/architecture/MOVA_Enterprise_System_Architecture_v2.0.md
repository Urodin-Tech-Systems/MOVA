   

**MOVA**

**ENTERPRISE SYSTEM ARCHITECTURE**

Management & Operations Value Application

Version 2.0  |  04 December 2026  |  Urodin Tech Systems

 

| **CONTROL** | **VALUE** |
| --- | --- |
| Document ID | UTS-MOVA-ARCH-002 |
| Status | Approved architecture direction for engineering commencement |
| Supersedes | Consolidates MOVA PRD v1.x and Actors, Roles, Permissions & Use Case Specification v0.1 |
| Companion | MOVA Product & Commercial Strategy document — separate deliverable |
| Scope | Architecture from development foundation through implementation, testing, deployment and operations |
One authoritative engineering guide. No separate design pack is required before development.

# DOCUMENT PURPOSE, AUTHORITY AND INTERPRETATION
This document establishes the target architecture and engineering rules for MOVA. It consolidates the original MOVA requirements and actor/permission model with the expanded capabilities approved by the product owner. It guides repository setup, domain design, implementation, security, data, APIs, offline synchronization, testing, deployment, migration and production operations.

MOVA is not a request-form application with disconnected modules added later. It is a configurable enterprise operations, resource-control and management platform connecting organizational decisions, commitments, physical resources, money, people, evidence and outcomes.

The original MOVA PRD's modularity, configuration-first approach, mobile-first usability, multi-site support, offline readiness, auditability and Django/PostgreSQL direction remain foundational. The original authorization model — organization, user, role, permission, scope and allowed action — is retained. Historical transactions must preserve the configuration and authority that applied when they occurred.

MUST = mandatory architecture constraint. A deviation requires an approved Architecture Decision Record (ADR).

SHOULD = preferred approach; deviation requires a documented engineering reason.

MAY = optional capability or implementation choice.

Capabilities may be delivered in phases, but their domain boundaries, identifiers, permissions and event contracts must be anticipated from the foundation.

Do not discover major product scope reactively during coding. Pause, document the gap and update the architecture/ADR before implementation proceeds.
## Product and portfolio boundaries
MOVA is a distinct UTS product with its own product identity, market proposition, deployment model, roadmap and commercial strategy. Engineering practices and reusable components may be shared across UTS products, but MOVA is not to be merged with UTS Smart POS + Merchant Inventory Tracker. MOVA manages organizational purchasing, stores, internal stock and resources; retail till/POS checkout remains outside this product.

MOVA may provide accounting-grade double-entry finance and management accounts. Statutory tax/accounting templates, payroll bureau services, banking-core functions and legal compliance certification require jurisdiction-specific specialist validation. AI-agent capabilities are intentionally excluded from this architecture document; secure APIs, permissions and events must nevertheless support future governed integrations.
# 1. SYSTEM DEFINITION AND TARGET OUTCOMES
MOVA is a configurable, modular, multi-organization enterprise operations platform coordinating requests, approvals, procurement, finance, inventory, assets, projects/grants, people operations, fleet, travel, logistics, contracts, compliance, documents and management intelligence through connected business records.

Organizational independence: customers administer ordinary structures, policies, rates, allowances, workflows, forms, numbering, reference data and modules without source-code changes.

Financial integrity: budgets, commitments, payments, receipts, advances, liquidations, accounting entries and reconciliations are controlled and reproducible.

Physical accountability: stock, assets, vehicles and field resources have custody, location, movement, condition and history.

Field continuity: permitted work continues offline; commands and attachments synchronize safely when connectivity returns and dependent operations resume.

Deployment flexibility: centralized SaaS, dedicated hosted, customer-hosted/on-premises and hybrid deployments.

Enterprise extensibility: domain modules, versioned APIs, events, adapters and configuration versions support future growth.
# 2. ARCHITECTURAL PRINCIPLES


| **Principle** | **Engineering consequence** |
| --- | --- |
| Configuration before hard-coding | Rates, allowances, thresholds, workflows, forms, numbering and policies are versioned data. |
| Domain ownership | Each domain owns its rules and records; cross-domain links use stable IDs and published services/events. |
| Transaction lifecycle integrity | Draft, submitted, approved, committed, received, posted, settled, liquidated and closed are distinct states. |
| Immutable history | Posted finance/stock events are corrected by reversal or adjustment, not destructive edits. |
| Offline-safe by design | Commands have client IDs, idempotency keys, dependency metadata and sync state. |
| Secure by default | Tenant, organization, scope, permission, workflow assignment and separation of duties enforced server-side. |
| Auditability | Critical actions preserve actor, time, source, evidence and configuration snapshot. |
| Modular monolith first | One deployable backend with clear domain boundaries; extract services only with evidence. |
| Portable deployment | Same product release across hosting models; avoid vendor lock-in. |
| Evidence-led delivery | Requirements map to code, tests, acceptance evidence and release notes. |
# 3. DEPLOYMENT AND HOSTING ARCHITECTURE
## 3.1 Four deployment models — approved


| **Model** | **Description and purpose** | **Position** |
| --- | --- | --- |
| A. Centralized multi-tenant SaaS | One centrally operated platform serving multiple customer tenants. Strict tenant isolation across database, files, caches, jobs, search, reports and support. | DEFAULT / PRIMARY |
| B. Dedicated hosted tenant | Dedicated logical or physical application/data environment operated by UTS or approved host. Supports stronger isolation, custom capacity, keys or maintenance windows. | SUPPORTED |
| C. Customer-hosted / on-premises | Runs in customer-controlled infrastructure, virtual machines or container environment. Customer controls network and data environment. | SUPPORTED |
| D. Hybrid / edge-connected | Central platform plus customer/site-local node(s) for permitted local continuity and controlled synchronization. | SUPPORTED |
## 3.2 Why centralized SaaS is default
Centralized multi-tenant SaaS is the best default for a bootstrapped UTS product: one controlled release train, lower per-customer infrastructure overhead, centralized monitoring and support, and consistent upgrades. It must not be implemented as a shared database protected only by UI filters. Tenant isolation is a first-class security property.
## 3.3 Shared deployment contract
The same signed application release must deploy to all four models. Environment configuration may change infrastructure endpoints, secrets, storage, identity providers and operational limits, not core business rules.

Use versioned, repeatable database migrations with prechecks, backup verification, health validation and documented rollback/forward-fix.

No routine customer-specific code forks. Use entitlements, configuration, adapters and governed extensions.

Each deployment manifest declares topology, supported versions, dependencies, backup policy, recovery objectives, security controls and upgrade channel.
## 3.4 Tenant and organization model
Tenant is the commercial/security boundary. Organization is the legal or operational entity within a tenant. A tenant may contain multiple organizations where licensed. Each organization may contain legal entities, business units, departments, regions, sites, projects, cost centres, warehouses and other scoped structures.

Every tenant-owned record carries immutable tenant_id. Organization-scoped records also carry organization_id. Enforce boundaries using application authorization, database constraints and PostgreSQL Row-Level Security (RLS) together. RLS is defence in depth, not a replacement for service authorization. Tenant context must be transaction-scoped and safely reset with connection pooling.
## 3.5 Deployment-specific requirements
Dedicated: isolate database and storage at minimum; support dedicated compute, encryption keys and network controls by contract.

Customer-hosted: provide container images, deployment templates, configuration samples, health checks, upgrade bundles, backup/restore tools and operator runbooks.

Hybrid: declare authoritative ownership per data domain. Local nodes capture identified commands/events; central authority validates and posts controlled transactions.

Never use last-write-wins for money, approvals, stock balances or asset custody. Hybrid conflict rules are domain-specific.
# 4. APPLICATION AND DOMAIN ARCHITECTURE
## 4.1 Logical layers


| **Layer** | **Responsibility** |
| --- | --- |
| Experience | Next.js responsive web/PWA, role-aware navigation, forms, dashboards, offline workspace. |
| Platform core | Identity, tenant context, organization hierarchy, authorization, configuration CMS, workflow, documents, notifications, audit, search and reference data. |
| Business domains | Finance, procurement, suppliers, inventory, assets, projects/grants, workforce, fleet, travel, logistics, contracts and compliance. |
| Integration boundary | Versioned APIs, webhooks, import/export and provider adapters. |
| Application infrastructure | Background workers, scheduler, cache, event/outbox processing, storage, monitoring. |
| Data | PostgreSQL transactional records, immutable journals/ledgers, object storage and derived reporting read models. |
## 4.2 Modular monolith
The initial backend MUST be a modular monolith. Django applications/packages map to business domains with explicit ownership and dependency rules. Modules communicate through application services and domain events, not direct access to another module's private tables or model methods. Shared-kernel code remains small.

Do not start with microservices. Distributed deployment, offline sync, finance and workflows already introduce complexity. Service extraction is considered only when measured scaling, security isolation, team ownership or reliability needs justify it and an ADR records the decision.
## 4.3 Capability catalogue


| **Domain** | **Required capability scope** |
| --- | --- |
| Platform & tenant control | Tenant lifecycle, provisioning, entitlements, environments, module activation, support access, health and release controls. |
| Organization administration/CMS | Organization profile, hierarchy, departments, sites, cost centres, projects, warehouses, calendars, policies, rates, allowances, forms, templates, numbering and reference data. |
| Identity & access | Users, invitations, authentication, MFA, sessions, roles, action permissions, scoped assignments, delegation and service accounts. |
| Workflow & requests | Dynamic forms, conditional routing, sequential/parallel approval, quorum, escalation, SLA, correction, rejection, cancellation and resubmission. |
| Finance & accounting | Budgets, commitments, advances, liquidation, cashbook, GL, AP/AR, payments, receipts, bank/mobile-money reconciliation, close and reports. |
| Procurement/suppliers | Requisitions, sourcing, RFQ, quotation comparison, supplier onboarding, PO, receipt, invoice match, payment, returns and supplier performance. |
| Inventory/warehousing | Items, units, warehouses, bins, lots, serials, expiry, receipts, issues, transfers, reservations, counts, valuation and replenishment. |
| Assets/maintenance | Asset register, acquisition, tagging, custody, assignment, verification, warranty, maintenance, depreciation interface, impairment and disposal. |
| Projects/programmes/grants | Funding sources, awards, budgets, workplans, activities, milestones, deliverables, expenditure attribution, burn rate and closeout. |
| People/workforce operations | Staff directory, assignments, leave, attendance, timesheets, training, advances, equipment custody and clearance. Payroll is an integration/extension. |
| Travel/accommodation | Travel authorization, itinerary, bookings, DSA/per diem, accommodation, advances, claims and liquidation. |
| Fleet/transport | Vehicles, drivers, trips, mileage, fuel, maintenance, licensing, insurance, incidents and cost analysis. |
| Logistics/distribution | Dispatch, route, consignment, proof of delivery, field deployment, equipment/stock allocation and returns. |
| Contracts/records | Supplier/service/grant agreements, obligations, renewals, expiry alerts, amendments, retention and linked evidence. |
| Risk/compliance/controls | Risk/control registers, policies, procurement compliance, SoD, exceptions, incidents, audit findings and corrective actions. |
| Documents | Metadata, versioning, classification, secure storage, retention, signatures/integrity and transaction linking. |
| Management intelligence | Operational, financial, stock, asset, project, risk and performance reporting. |
## 4.4 Connected transaction model
Every business transaction receives an immutable internal ID and human-readable reference. Link it to originating request, budget line, project/grant, cost centre, supplier, warehouse, receipt, invoice, payment, advance, liquidation, asset, employee, vehicle, document and audit trail using typed relationships. Free-text references are not sufficient for core financial or stock relationships.

Shared dimensions include tenant, organization, legal entity, department, site, project, fund/source, currency, fiscal period, requester, accountable owner, counterparty, location, evidence and lifecycle status.
# 5. ORGANIZATION ADMINISTRATION AND CONFIGURATION CMS
## 5.1 Purpose
MOVA must include a full organization administration console. It is not just user management. It is the customer's control surface for maintaining stable organizational facts and operating rules without changing source code.
## 5.2 Configuration catalogue
Organization identity: registered/trading name, identifiers, address, contacts, logo, fiscal year, base currency, timezone, locale and document identity.

Structure: legal entities, divisions, departments, units, regions, districts, sites, branches, warehouses, cost centres, projects, programmes and reporting relationships.

People and authority: users, roles, permission bundles, scoped assignments, approval authorities, acting appointments and delegation dates.

Policies and rates: lunch allowance, per diem/DSA, accommodation ceilings, mileage/fuel rates, communication/field allowances, petty-cash ceilings, procurement thresholds and asset assignment rules.

Finance settings: chart of accounts, budget structure, fiscal periods, currencies, exchange-rate basis, payment channels, cash/bank/mobile-money accounts, categories and approval thresholds.

Operational masters: items, units, categories, suppliers, service providers, asset classes, vehicle types, locations and request categories.

Workflow/form settings: request forms, mandatory fields, validation, workflows, conditional routing, approval groups, escalation, SLA, rejection/return rules and notifications.

Documents and numbering: PO/GRN/invoice/payment references, templates, signature blocks, retention and required attachments.

Modules/dashboards: licensed modules, enabled features, navigation, dashboards, reports and notification preferences.
## 5.3 Example — standard lunch allowance
An authorized organization administrator can define a standard lunch allowance with amount, currency, eligibility, unit (per person/per day), effective dates, funding/project overrides, evidence requirements and approval authority. The amount is configuration data, not hard-coded code.

A submitted transaction snapshots the rate, policy version, effective date and calculation basis. A future rate change does not rewrite an existing request, approval or claim. The new rate applies only to eligible transactions under its effective-date rules.
## 5.4 Configuration lifecycle
Configuration objects are versioned and have draft, active and retired states; effective dates apply where history depends on them.

Critical settings may require maker-checker approval and scheduled activation.

Preview/simulation shows which future transactions are affected before activation.

Published workflow, form, rate, budget policy and template versions are immutable; changes create new versions.

Existing transactions retain the configuration version, approver chain, rates, form schema and policy rules used at submission/approval.

Audit every change with actor, timestamp, before/after values, reason, approval and activation context.

Support access is time-limited, scoped, customer-approved and audited.
## 5.5 Platform CMS versus organization CMS
Platform administrators manage tenant provisioning, product-level settings, entitlements, release channels, system health and support operations. Organization administrators manage only their own permitted operating environment. Customer administrators must never access platform-wide controls or another tenant.
# 6. IDENTITY, AUTHORIZATION AND GOVERNANCE
Authorization is evaluated as authenticated identity → active account → tenant membership → organization membership → role/permission → scope → resource relationship → workflow assignment → policy constraints → allowed action. Job title alone never grants access.

Use action-level permissions, e.g. finance.advance.create, finance.liquidation.review, procurement.po.approve, inventory.stock.issue, asset.assignment.confirm, configuration.allowance.publish and report.export.

Support role bundles, multiple roles where permitted, temporary assignments and scope by organization, legal entity, department, site, project, warehouse and record ownership.

Enforce authorization on every API command, background job, export, file download and sync operation.

Apply field-level restrictions for sensitive personal, financial, supplier and HR data.

Deny by default for unknown permissions, missing scope, expired delegation or unresolved identity.
## Separation of duties
Support configurable SoD rules: requester cannot approve own request; buyer cannot be sole approver of own supplier selection; goods receipt and payment release may be separated; journal preparation and posting may be separated. Stronger organization, donor or regulatory rules may apply.
## Approval authority and delegation
Approval authority is a governed assignment with scope, transaction limits, effective dates, permitted transaction types, acting/delegation relationships and escalation. Delegation is explicit, time-bound, auditable and visible in transaction history. An approver cannot delegate authority they do not possess.
# 7. WORKFLOW AND BUSINESS PROCESS ENGINE
Configurable sequential/parallel stages, conditional branches, amount thresholds, category/project/site routing, quorum, required roles, dynamic approver resolution, delegation, reassignment, escalation, reminders and SLA.

Draft, submit, approve, reject, return for correction, resubmit, cancel, withdraw, recall where permitted, suspend and controlled reopen.

Version workflow definitions; snapshot exact workflow and approval assignments on each transaction.

Simulate workflows and test cases before publishing; support safe activation and rollback for new transactions.

Reuse workflow definitions across finance, procurement, travel, assets, people operations and other domains.

Workflow approval is not the same as business completion. Approval does not mean funds were paid, goods received, stock issued or an asset assigned. Each domain performs its own validated transition and creates its own business record. Long-running processes persist state, tasks, timers and correlation IDs; they must not rely on an HTTP request or in-memory task.
# 8. FINANCE AND ACCOUNTING ARCHITECTURE
## 8.1 Finance scope
Finance is a connected control system: budget planning/control, commitments, cash/bank/mobile-money management, payment/receipt processing, advances and liquidation, expenses, supplier/customer balances, accounting entries, reconciliation and financial close.
## 8.2 Financial subdomains
Chart of accounts, account classes, fiscal years/periods, journals, general ledger and trial balance.

Budget planning, revisions, allocations, releases, reservations, commitments, actual expenditure, available balance, variance and forecasting.

Accounts payable: invoices, credit notes, due dates, matching, approval, payment scheduling, partial settlement and aging.

Accounts receivable: invoices/debtor balances, receipts, allocations, credit notes and aging where required.

Cash management: cashboxes, bank accounts, mobile-money wallets, transfers, deposits, withdrawals, reconciliations and cash counts.

Advances/imprests: requests, authorization, disbursement, beneficiary, purpose, funding source, due date, evidence, liquidation, refund and recovery.

Expenses/claims: staff claims, travel claims, mileage, allowances, receipts and policy checks.

Period management: month-end/year-end, accruals, prepayments, adjustments, reconciliations and closing controls.
## 8.3 Double-entry ledger
Finance MUST use balanced double-entry accounting for accounting-grade posting. Each journal has unique number, accounting date, source date, currency, exchange-rate basis, debit/credit lines, account, dimensions, source document, posting user, period and reversal relationship. Debits equal credits per journal in ledger currency. Posted journals are immutable.

Operational modules publish validated accounting events or request postings through finance application services. They never write directly to GL tables. Mapping configuration maps event types to accounts/dimensions. Posting failure is visible and retryable without duplicate journals.
## 8.4 Budget lifecycle
Budgets are dimensioned by organization, fiscal period, project/grant, funder/source, cost centre, department, site, account/category and other configured dimensions. Support original budget, revisions, transfers, releases, reservations, commitments, actual expenditure, encumbrances, available balance and variance.

Budget policy may hard-stop, warn, require exception approval, allow tolerance or disable control by fund/source and transaction class. Reservations are idempotent and are released or converted into commitments/actuals at defined lifecycle points. Never count the same amount as both reserved and spent.
## 8.5 Advances, imprests and liquidation — first-class capability
Liquidation is a first-class finance process for travel advances, activity/project advances, operational imprests, field advances, procurement advances and other configured advance types. It is not merely an attachment upload or generic expense claim.
### Advance and liquidation lifecycle
Create advance request with beneficiary, purpose, amount, currency, project/funder, budget line, cost centre, site, activity, expected use dates and evidence.

Validate eligibility, outstanding advances, budget, policy limits and approval authority.

Route for approval. Approval creates a reservation/commitment where configured.

Disburse through cash, bank, mobile money or another channel. Record actual date, reference, payee, fees and evidence.

Create open advance balance with due date, responsible person, purpose and liquidation requirements.

Beneficiary submits itemized liquidation: expenditure date, vendor, category, amount, receipt/evidence, activity and project allocation.

Calculate eligible expenditure, unsupported/ineligible items, amount spent, refundable balance, additional amount potentially payable and remaining balance.

Reviewer validates evidence, policy, arithmetic, duplicates, budget/project attribution and required approvals; approve, reject or return for correction.

Upon approval, post eligible expenses and clear the advance receivable/liability under configured accounting treatment.

If funds remain, record refund receipt, reconcile it and clear the balance. If approved spending exceeds the advance, create a separately approved reimbursement/payable.

Close only when balance is zero or an authorized residual disposition is recorded; preserve complete evidence and audit trail.

| **Liquidation outcome** | **Required treatment** |
| --- | --- |
| Fully liquidated | Approved expense equals advance; clear advance and post eligible expense. |
| Unused funds returned | Record refund amount, channel, reference and date; reconcile and clear balance. |
| Refund still outstanding | Keep advance open; do not mark liquidated. |
| Overspend | Create separate approved reimbursement/payable; never silently increase original advance. |
| Partially supported | Accept supported lines; hold/reject unsupported lines; request correction or exception. |
| Ineligible expense | Record reason and recovery/write-off route; no silent acceptance. |
| Missing receipt | Use configured declaration/evidence and elevated approval; never fabricate evidence. |
| Overdue | Escalate, notify and expose aging; policy may restrict further advances. |
## 8.6 Payment and receipt sequence flexibility
MOVA must not assume one universal order between purchase, delivery, invoice and payment. Support goods-before-payment, payment-before-goods, deposits, supplier advances, partial receipts, partial payments, milestone payments, service contracts and exceptions. The PO/contract records contractual terms; actual sequence is preserved as events.

For physical goods, default control is receipt and inspection before final payment unless approved policy permits prepayment/deposit/supplier advance/milestone payment. Services use service-entry/acceptance confirmation. Partial delivery and partial payment are independently supported.
## 8.7 Reconciliation
Bank statement import, mapping, duplicate detection, matching, unmatched-item queues, fees, reversals and sign-off.

Cash counts with expected versus actual balance, variance reason and approval where configured.

Mobile-money statement/import reconciliation with provider references and fees.

Supplier statement and customer/debtor reconciliation where enabled.

Advance/liquidation reconciliation and outstanding-balance aging.

Stock-to-ledger reconciliation between inventory valuation and GL control accounts.
## 8.8 Financial close
Month-end close is a controlled checklist, never a reset of transaction data. Check pending approvals, unposted transactions, unliquidated advances, unreconciled bank/cash/mobile-money accounts, supplier invoices, inventory valuation, accruals and exceptions. Closing blocks unauthorized backdated postings. Reopening requires elevated permission and audit. Annual close rolls forward balances without deleting history.
# 9. PROCUREMENT AND SUPPLIER MANAGEMENT
## 9.1 Procure-to-pay lifecycle
Identify need and create requisition with specifications, quantities, delivery location, date, project, fund, budget line and justification.

Validate budget/policy; reserve or commit budget at configured stage.

Select sourcing strategy: direct purchase, quotations/RFQ, tender, framework contract, emergency procurement or configured route.

Onboard suppliers, validate eligibility, due diligence and conflict-of-interest declarations.

Issue RFQ/tender, capture responses, compare quotations, evaluate technical/commercial criteria and approve award.

Release PO/contract with quantities, prices, taxes, delivery schedule, payment terms, milestones and amendments.

Receive/inspect goods or confirm services; record partial receipt, rejected/damaged/short delivery, lot/serial/expiry, location and evidence.

Capture supplier invoice, detect duplicates, verify and match.

Approve and execute payment, partial settlement, fees and reconciliation.

Close PO/contract when delivery, invoice and financial obligations are complete; retain procurement file.
## 9.2 Supported order variations


| **Scenario** | **MOVA process** |
| --- | --- |
| Receipt then payment | PO → goods receipt/inspection → invoice match → payment approval → payment → reconciliation. |
| Deposit/prepayment | PO/contract → approved advance → payment → receipt/service completion → invoice match → apply advance → final settlement. |
| Partial delivery | Multiple receipts against PO; remaining quantity remains open; accepted/rejected quantities distinct. |
| Partial payment | Multiple payment allocations against invoice/PO; outstanding payable remains visible. |
| Services | Service confirmation/milestone acceptance → invoice verification → payment; no forced physical goods receipt. |
| Emergency purchase | Configured emergency route with justification, authority, evidence and post-event review. |
| Invoice before receipt | Capture and hold invoice pending receipt/match; invoice does not imply receipt or authorize final payment. |
## 9.3 Matching
Support configurable PO–goods receipt–invoice three-way matching for goods and PO/contract–service confirmation–invoice matching for services. Tolerances may vary by item, supplier, category, amount and policy. Exceptions require reason, resolution and approval. Match quantity accepted, rejected goods, price, taxes/charges, freight, discounts, partial delivery and authorized amendments.
## 9.4 Supplier management
Supplier master, legal/contact data, restricted bank details, tax IDs, registration, categories, sites and status.

Due diligence, eligibility, conflicts, insurance/certificates and expiry alerts.

Contracts, performance, delivery quality, lead times, pricing history, disputes and balances.

Future supplier portal via scoped external identity; never expose internal procurement data.
# 10. INVENTORY, STORES AND WAREHOUSING
Distinguish item master, unit of measure and pack conversions, stockable/non-stockable items, lot/batch, serial, expiry, warehouse, bin, owner/project/fund and valuation method. Stock item is not automatically a fixed asset.

Purchase receipt, supplier return, inspection, put-away, internal issue, requisition, transfer, dispatch, delivery, field return, reservation, allocation, adjustment, write-off and count.

Multiple warehouses, sites, stores, sublocations, bins and in-transit locations.

Batch/lot and serial traceability, expiry/FEFO controls and recall support.

FIFO or weighted-average valuation by configured policy/item class; cost layers and landed-cost allocation.

Reorder points, min/max, lead times, replenishment suggestions, demand history, aging and slow-moving/dead stock.

Physical counts, blind counts where appropriate, variance review and approved adjustments.

Every movement is a ledger event with source document, from/to location, item, quantity, unit, cost impact, actor, timestamp and reason. Posted movements are immutable; corrections use reversal/adjustment. Stock balance is derived from movements, not an editable number. Reservations differ from physical on-hand and available-to-promise.

Offline stock issue/receipt/transfer capture is allowed only for explicitly enabled sites/users and bounded rules. Sync validates stock, reservation, authority and period. Conflicts go to review; never silently create negative stock or overwrite central movements.
# 11. ASSET AND MAINTENANCE MANAGEMENT
MOVA includes a complete asset capability for laptops, desktops, phones, printers, medical equipment, furniture, generators, vehicles, tools and other configured classes. Distinguish capital/fixed assets from consumable inventory and low-value tracked items by organization policy.

Acquire through procurement, donation, transfer-in or opening balance.

Create asset record with tag/QR/barcode, description, class, serial/IMEI, make/model, acquisition date/cost, supplier/donor, warranty, funding, project, location and condition.

Classify capitalized, controlled low-value, leased, donated or non-capitalized under policy.

Assign to employee, custodian, department, site, project, vehicle or location; capture acknowledgement and issue condition.

Track transfer, temporary loan, repair dispatch, replacement, upgrade and custody change with acknowledgement.

Schedule preventive maintenance and warranty actions; create work orders, service records, parts, costs, downtime and vendor history.

Verify periodically; record present, missing, damaged, moved, untagged or unverified status and corrective action.

Record incidents, theft/loss, damage, impairment, insurance claims, write-off and disposal approval.

Return on staff transfer/exit or project closeout; clear custody and preserve history.
## Employee equipment assignment
A laptop assigned to an employee is a custody relationship, not a free-text employee field. Link asset ID, employee ID, issue date, condition, accessories, serial number, issuing officer, acceptance acknowledgement, expected return conditions and subsequent transfers/repairs/returns. Current assignment is derived from active custody history.
## Depreciation and accounting
Asset module maintains operational asset data and depreciation parameters. Depreciation postings flow through finance using approved method, useful life, residual value and start date. Tax depreciation/statutory treatment requires local professional validation. Disposal records proceeds, cost, accumulated depreciation and gain/loss under configured rules.
# 12. PROJECTS, PROGRAMMES AND GRANTS
Donor/funder register, grant agreements, award value/currency, dates, restrictions, reporting conditions and documents.

Projects, objectives, sites, workplans, activities, milestones, deliverables, indicators and owners.

Budget by funder, project, activity, category, period, site and cost centre; revisions and transfers.

Commitments, expenditure, procurement, stock consumption, asset allocation, travel and staff time attribution.

Burn rate, budget-versus-actual, forecasts, milestone status, evidence, site comparisons and closeout.

Grant-specific sourcing thresholds, approval paths, allowable-cost rules, document requirements and closeout checklists.

Funding source and grant restrictions must follow linked transactions. Reallocation requires an authorized transaction, not editing a label. Grant closeout identifies outstanding commitments, advances/liquidations, stock, assets, contracts, receivables and reporting obligations.
# 13. PEOPLE AND WORKFORCE OPERATIONS
MOVA supports operational workforce processes without initially becoming a specialist HR/payroll bureau.

Staff/worker directory, engagement type, IDs, department/site/project assignments, manager and status.

Leave, attendance, field attendance, timesheets, work allocation, training and travel eligibility where configured.

Staff advances, expense claims, allowances, reimbursements and liquidation.

Asset/equipment custody: devices, access cards, keys, uniforms, tools and issued resources.

Onboarding, transfer, exit, clearance, asset return, outstanding advance/liquidation, document checklist and access revocation.

Payroll integration/export and cost allocation; payroll engine remains optional specialist integration/extension.
# 14. TRAVEL, FLEET AND LOGISTICS
## Travel and accommodation
Travel request with purpose, itinerary, travellers, destination, dates, project/activity, transport and accommodation.

Configurable DSA/per diem/lunch/accommodation/mileage rates, eligibility, exceptions and effective dates.

Approval, booking, travel authorization, evidence, advances, claims, expense capture and liquidation.

Post-trip report, deliverables, attendance and linked project activity evidence.
## Fleet
Vehicle register, ownership/lease, registration, insurance, inspection, licence, capacity, fuel type and status.

Driver authorization/licence expiry, trip assignment, passengers/consignment, odometer, mileage and purpose.

Fuel issue/purchase, litres, unit price, vendor, odometer, fuel card/advance and consumption analysis.

Preventive/corrective maintenance, parts, downtime, accident, insurance claim and total cost of ownership.
## Logistics
Dispatch planning, route/stops, consignment, driver/vehicle, delivery expectation and receiving party.

Proof of delivery with timestamp, signature/photo/document, partial delivery, refusal, damage, failure and return.

Field deployment of people, vehicles, stock and assets; return, condition check and reconciliation.
# 15. CONTRACTS, DOCUMENTS AND RECORDS
Documents are governed records, not loose attachments. Store file bytes in object storage; store metadata, permissions, versions, hashes, classifications, retention and links in the application database. Validate files, limit size/type, scan uploads and serve through short-lived authorized URLs.

Document types, metadata schemas, required-document rules, versions, approval/signature state and retention.

Link documents to requests, quotations, POs, receipts, invoices, payments, liquidations, assets, employees, contracts, projects and audit cases.

Version history, supersession, legal hold, archive and controlled disposal.

PDF generation for vouchers, POs, goods received notes, payment vouchers, asset issue forms and liquidation statements.

Integrity hashes, uploader, source, timestamp and access/download audit for sensitive records.

Contract register covers supplier/service, lease, insurance, grant and other agreements. Track parties, value, currency, dates, renewal, obligations, deliverables, payment milestones, owner, notice periods, amendments and linked transactions.
# 16. RISK, COMPLIANCE AND INTERNAL CONTROL
Risk register: category, likelihood, impact, owner, mitigation, residual risk, review date and status.

Control register mapped to process, risk, evidence, owner, frequency and test outcome.

Policy register, acknowledgements, compliance checklists and scheduled reviews.

Procurement compliance: threshold, sourcing route, quotations, evaluation, conflicts, approvals and exception evidence.

Audit findings, incidents, investigations, corrective actions, owners, due dates and closure evidence.

Exception queues for unmatched invoices, stock variances, overdue advances, failed sync, expired contracts, missing assets and budget overruns.

MOVA provides control evidence and workflow support; it does not automatically certify legal compliance. Organization policies and jurisdiction obligations require competent validation.
# 17. OFFLINE-FIRST APPLICATION AND SYNCHRONIZATION
## 17.1 Required model
Offline is a core capability, not a future add-on. The web application must be installable as a PWA where supported and provide an intentional offline workspace. Users must see whether data is current, cached, pending, syncing, synchronized, rejected or in conflict.
## 17.2 Client architecture
Service worker for application-shell caching and controlled updates.

IndexedDB for permitted local records, drafts, outbox commands and sync metadata; encrypt sensitive local data where platform support permits.

Local attachment queue with validation, upload retry and integrity hash.

Device registration, device identity, local command sequence and last successful sync cursor.

Explicit offline permission and cache policies; never cache records outside user scope.

Local data expiry and remote logout/session-revocation handling; secure wipe where feasible.
## 17.3 Synchronization protocol
User action creates UUID command ID, idempotency key, device ID, local sequence, entity reference, expected version, timestamp and payload.

Client stores command and attachments in durable local outbox and displays Pending Sync.

When online, client authenticates and submits commands in dependency order to versioned sync endpoint.

Server validates identity, tenant, permission, scope, policy version, resource state, idempotency and domain invariants.

Server accepts, rejects or marks conflict with stable response and authoritative server reference.

Accepted commands commit transactionally and publish domain events through transactional outbox.

Client receives authoritative state, permanent IDs, server sequence/cursor and conflict/rejection details.

Client updates local read models, clears completed outbox items and resumes linked workflows from authoritative state.

Failures retry with bounded backoff; users can inspect and resolve actionable errors.
## 17.4 Offline policy by transaction class


| **Transaction** | **Offline rule** |
| --- | --- |
| Drafts/data capture | Allowed for cached forms and authorized scope; explicitly local-only. |
| Routine observations/checklists | May queue offline; server validates on sync. |
| Stock counts | Capture offline against count session/version; approval and adjustment after central validation. |
| Stock issue/receipt/transfer | Only for enabled sites/users and bounded rules; central stock ledger remains authoritative. |
| Requests/approvals | Draft/submission may queue by policy. High-risk approval is not final until server confirms current authority/workflow. |
| Payments, bank transfers, journal posting | Never execute or mark complete offline. Capture preparation only; final posting requires online authority. |
| Budget commitments/liquidation approval | Draft offline; reservation, approval, settlement and ledger posting require server validation. |
| Asset custody acknowledgement | May capture local acknowledgement; sync validates current assignment and prevents conflicting custody. |
## 17.5 Conflict resolution
Conflict policy is domain-specific. Draft text may support user-assisted merge. Reference data refreshes from server. Duplicate command IDs return the original result. Stock conflicts reconcile against movement history. Approval conflicts reject stale decisions and require re-review. Finance conflicts never auto-merge. Asset custody conflicts require current custodian/location verification. Last-write-wins is prohibited for business-critical state.
## 17.6 Linked operations and dependencies
The sync engine understands dependencies. If an offline requisition references a locally created project/activity, the server acknowledges the parent and maps its temporary local ID to a permanent server ID before accepting dependent commands. Users see one connected process, not orphaned records. If a parent fails, dependent commands are held with explanation.
## 17.7 Offline security
Encrypt sensitive local data at rest where supported; do not store long-lived credentials in browser storage.

Use short-lived tokens, revocation controls and device registration.

Re-check permission and configuration during sync; cached permissions never override server revocation.

Provide sync diagnostics, retries, manual retry and redacted support diagnostics.

Test browser termination, device restart, network flapping, duplicate sends, partial uploads, stale sessions, expired permissions and schema upgrades.
# 18. DATA ARCHITECTURE


| **Store** | **Role** |
| --- | --- |
| PostgreSQL | Authoritative transactional records, tenant boundaries, ledger, stock movements, workflow, configuration versions, audit and sync records. |
| S3-compatible object storage | Documents, images, PDFs, evidence, imports/exports and backup artifacts. |
| Redis | Cache, rate limiting, task coordination; never authoritative business state. |
| Background workers | Imports, reports, notifications, file processing, scheduled workflows, reconciliation and integrations. |
| Read models/analytics | Derived dashboards and reports; reproducible from authoritative records and tenant-scoped. |
## Data modelling rules
UUID primary IDs; separate human-readable references per tenant/organization/type/period.

Explicit tenant_id and applicable organization_id on tenant-owned records; use foreign keys/composite constraints.

Decimal/numeric for money and quantities; never binary floating point for financial calculation.

Store currency, amount, exchange-rate source/date/rate and base equivalent when conversion is used.

Store timestamps in UTC; retain business timezone and accounting date separately.

Use effective-dated/versioned configuration for rates, policies, roles, workflows and structures where history matters.

Explicit states/transitions; no arbitrary status text.

Track created_by, updated_by, source_channel, device_id, correlation_id and audit references on critical records.

Retire master data rather than deleting records referenced by transactions.

Enforce storage-level invariants where possible.
## Events and transactional outbox
Publish business events only after originating database transaction commits. Use transactional outbox so domain changes and publication intent commit atomically. Consumers are idempotent and track event IDs. Event envelope includes schema version, tenant, organization, aggregate ID/version, type, occurred-at, actor/source and correlation ID. Delivery is at-least-once; consumers tolerate duplicates.
## Audit
Append-only audit events cover authentication/security, permissions, configuration, approvals, posting, payment, receipt, stock movement, asset custody, exports, support access and other critical actions. Record actor, acting-as/delegation context, tenant, target, action, timestamp, source/device, reason, correlation ID and before/after diff where appropriate. Restrict access and protect integrity.
# 19. API AND INTEGRATION ARCHITECTURE
Versioned REST APIs under stable prefix such as /api/v1; consistent resource naming, pagination, filtering and validation errors.

OpenAPI specification generated and maintained in CI; breaking changes require version/deprecation policy.

Idempotency keys for commands creating finance, stock, payment, receipt, workflow or other critical records.

Explicit command endpoints for state transitions; no unrestricted PATCH of status.

Signed webhooks with retries, replay protection and delivery logs.

Rate limiting, request-size limits, authentication scopes and tenant-aware authorization.
## Integration catalogue
MRA EIS optional connector, subject to current developer onboarding, test/certification and supported API scope; do not claim production compatibility before verification.

Airtel Money and TNM Mpamba adapters only where official merchant APIs and agreements are available; statement import is fallback.

Bank statement imports, reconciliation formats and direct APIs where available and contractually authorized.

Email/SMS adapters; WhatsApp only through legitimate supported business APIs.

Microsoft 365/Google Workspace for scoped email, calendar, document or identity integration.

OIDC/SAML identity providers and MFA where required.

Accounting/payroll/HR integrations through controlled imports/exports or APIs.

Barcode/QR hardware, printers and device capabilities.

GIS/maps through replaceable provider adapters.

Every integration has credentials, tenant scope, health, rate limits, retry policy, mapping version, last success, error queue and diagnostics. External failure must not corrupt core records. Use staging, idempotency and reconciliation. Never assume an API exists for every customer.
# 20. SECURITY, PRIVACY AND TRUST
TLS for all traffic; secure cookies/sessions; modern password hashing; MFA for privileged/sensitive roles.

Tenant isolation across DB, object storage, search, cache, jobs, exports, analytics and support.

RLS as defence in depth; transaction-scoped tenant context and connection-pool context reset.

Input validation, output encoding, CSRF protection where applicable, secure CORS/CSP, SSRF controls, upload scanning and malware scanning integration.

Secrets manager/environment injection; no secrets in source, client bundles or logs.

Encryption at rest for DB, backups and object storage; key rotation and customer-specific keys where tier requires.

Least privilege for staff, service accounts, CI/CD and infrastructure; just-in-time production access.

Dependency/static/secret/container scanning, penetration testing and patch management.

Design for data minimization, purpose limitation, access logging, retention, export, correction and lawful deletion where applicable. Classify data and apply field-level access and retention. Personal data in documents, offline caches, exports and logs receives equivalent protection. Customer contracts and local legal review determine controller/processor obligations.

UTS support has no standing unrestricted customer-data access. Support sessions require customer-authorized purpose, scope and expiry, and are audited. Break-glass access is exceptional, alerted and reviewed. Never copy production data into development/test without approved masking.

Threat model must cover cross-tenant exposure, IDOR, privilege escalation, stale offline permission, forged sync commands, replay/duplicate payment, workflow manipulation, malicious uploads, support misuse, compromised credentials, backup exposure and integration secret leakage.
# 21. TECHNOLOGY STACK AND ENGINEERING STANDARDS


| **Area** | **Baseline** | **Notes** |
| --- | --- | --- |
| Frontend | Next.js, React, TypeScript, Tailwind | Responsive web/PWA and offline workspace. |
| Backend | Python, Django, Django REST Framework | Modular monolith, domain services, API-first. |
| Database | PostgreSQL | RLS, constraints, transactions and migrations. |
| Cache/broker | Redis | Cache/task coordination, not ledger. |
| Background tasks | Celery or equivalent durable workers | Retries, scheduling, idempotency and error handling. |
| File storage | S3-compatible object storage | Local adapter for development; managed/customer-hosted profiles. |
| API contract | OpenAPI | Versioned, testable interface. |
| Runtime | Docker/OCI containers | Compose for development/small installs; orchestration when justified. |
| CI/CD | GitHub Actions or equivalent | Tests, security scans, build provenance and controlled promotion. |
| Observability | Structured logs, metrics, traces, error monitoring | Correlation IDs and tenant-safe diagnostics. |
| Testing | pytest/Django, API, frontend and Playwright E2E | Domain invariants, isolation, offline sync and E2E. |
Retain original Next.js/React/Tailwind + Django/DRF + PostgreSQL direction. Add durable background processing, Redis where justified, S3-compatible storage, PWA/IndexedDB sync, OpenAPI, observability and container deployment. SQLite may support isolated lightweight unit tests only; it is not proof of PostgreSQL/RLS/transaction correctness.
## Proposed repository structure
`mova/`

`  apps/web/                 # Next.js user interface and PWA`

`  apps/api/                 # Django project and API routing`

`  modules/                  # Domain applications`

`  platform/                 # Tenant, permissions, audit, config, documents, events`

`  integrations/             # Provider adapters and import/export`

`  workers/                  # Async and scheduled tasks`

`  shared/                   # Small stable primitives`

`  infra/                    # Containers, deployment, IaC, monitoring`

`  docs/                     # Architecture, ADRs, runbooks, threat model`

`  tests/                    # Contract, integration, isolation, E2E, performance`

`  scripts/                  # Safe development/operations utilities`

This is a logical target, not an instruction to create empty directories prematurely. Refine it during implementation while preserving domain ownership.
# 22. NON-FUNCTIONAL REQUIREMENTS


| **Quality** | **Acceptance direction** |
| --- | --- |
| Availability | Define per deployment tier; monitor health and publish maintenance windows. No unsupported uptime promise. |
| Performance | Target p95 under 500 ms for common authenticated reads at agreed pilot load, excluding large reports/external calls; measure. |
| Scalability | Scale stateless web/API and workers horizontally; isolate reports/imports from interactive requests. |
| Recovery | Define/test RPO/RTO by customer tier. Backup without restore test is insufficient. |
| Security | No unresolved critical/high finding at production release without formally accepted risk. |
| Offline reliability | Commands survive app/browser restart; replay is idempotent; sync state/errors visible. |
| Accessibility | Target WCAG 2.2 AA for core workflows, subject to tested scope. |
| Maintainability | Domain ownership, typed interfaces, automated tests, migrations and ADRs. |
| Auditability | Critical actions reconstructable from actor, time, source, evidence and configuration snapshot. |
| Portability | Same release deployable in all four models with documented environment profiles. |
| Localization | Currency, date/time, locale, timezone, language, number formats and terminology configurable. |
# 23. REPORTING AND MANAGEMENT INTELLIGENCE
Reports are role-aware, tenant-scoped, reproducible and traceable to source transactions. Operational dashboards use read models; accounting statements use posted ledger data. Reports expose data freshness, filters, period, currency, scope and metric definitions.

Executive: operational health, pending decisions, budget, project performance, procurement pipeline, cash, risks and exceptions.

Finance: budget-vs-actual, commitments, cashbook, reconciliation, GL, trial balance, AP/AR aging, advances/liquidation aging, expenses and close.

Procurement: cycle time, sourcing method, supplier performance, PO status, delivery variance, match exceptions and compliance.

Inventory: on-hand/available/reserved, movements, valuation, expiry, aging, count variance, reorder and consumption.

Assets: register, custody, employee assignments, verification, maintenance, warranty, loss/damage and disposal.

Projects/grants: burn rate, funding restrictions, activity progress, site comparison, deliverables and closeout.

People/travel/fleet: leave, attendance, timesheets, advances, liquidation, vehicle utilization, fuel and maintenance.

Administration: access, role changes, workflow bottlenecks, sync health, audit and configuration.

Exports are permission-controlled, logged and tenant-scoped. Sensitive exports may require reason, approval, watermark or expiry. CSV/Excel/PDF retain currency, dates, filters, source references and generated-at metadata. Large exports run asynchronously with secure download links.
# 24. NOTIFICATIONS AND COMMUNICATION
Event-driven notifications support in-app, email and SMS adapters; other channels only when supported. Events include approvals, returns, overdue liquidation, PO status, delivery, asset return, contract expiry, low stock, budget threshold, failed sync and security alerts. A notification is a prompt, not proof of transaction completion.
# 25. TESTING AND QUALITY ENGINEERING
## 25.1 Test layers
Unit tests for calculations, validators, transitions, policy rules and permission decisions.

Integration tests for database transactions, RLS, outbox, workers, storage, APIs and provider contracts.

Contract tests for APIs, webhooks, sync payloads and integration mappings.

End-to-end tests for complete cross-module lifecycles.

Security tests for tenant isolation, escalation, IDOR, CSRF, XSS, upload safety, secrets and support access.

Offline tests for persistence, retries, replay, dependencies, stale data, conflicts and browser restarts.

Performance/load tests for core workflows, reporting, imports and concurrent tenants.

Backup/restore and disaster recovery exercises.
## 25.2 Mandatory end-to-end acceptance scenarios
Requisition → budget → approval → RFQ/evaluation → PO → partial receipt → invoice match → partial payment → reconciliation → completion and audit file.

Advance → budget → approval → disbursement → partial liquidation → evidence review → unused-funds refund → ledger posting → closeout.

Advance overspend → liquidation review → additional reimbursement approval → payment → reconciliation → close.

Travel request → configured DSA/lunch/accommodation → approval → advance → travel → expenses → liquidation → refund/reimbursement.

Laptop procurement → receipt → asset tag → employee assignment acknowledgement → transfer → exit return → verification/maintenance.

Stock requisition → approval → issue → field use → partial return → stock reconciliation and project cost attribution.

Offline field request/count → device restart → reconnect → sync → conflict resolution → linked central records and reporting.

Tenant A attempts to access Tenant B API/file/report/cache/search/job/export; all denied and audited.

Allowance/workflow changes after submission; historical transaction retains original version and future transaction uses new effective version.

Month-end close with open advances, unposted invoices and unreconciled bank entries; close blocks or records authorized exceptions.
## 25.3 Release gates
Migrations apply to fresh database and supported upgrade path.

Automated tests pass; business invariants and tenant isolation are release-blocking.

No unresolved critical/high security finding without formally approved risk acceptance.

No data-loss or duplicate-posting defect in finance, procurement, inventory, assets or sync.

Restore from backup demonstrated in clean environment.

Deployment and rollback/forward-fix runbooks current.

Observability, alerts, audit and support diagnostics verified.

Acceptance evidence and release notes stored with release.
# 26. DEVELOPMENT, DELIVERY AND GOVERNANCE
## 26.1 PLAN / BUILD discipline
Follow the disciplined UTS OpsPilot approach. PLAN is used for repository inspection, requirements interpretation, architecture/security review, implementation planning, documentation and independent review. BUILD is used only for approved implementation tasks with explicit file boundaries, permitted commands, tests, Git boundaries and prohibited operations.

Do not discover major scope reactively during coding. If a missing capability or ambiguity is exposed, stop affected work, record the gap, propose a decision and update the architecture/ADR before proceeding. Changes to business policy, data ownership, security, offline consistency or financial semantics require explicit review.
## 26.2 Architecture Decision Records
Maintain numbered ADRs with context, decision, alternatives, consequences, security impact, migration impact, owner and status. Initial ADRs cover modular monolith; four deployment models; tenant isolation/RLS; offline command sync; finance ledger/posting; inventory valuation; procurement receipt/payment flexibility; configuration versioning; workflow engine; object storage; background processing; outbox; identity/SSO; and extension strategy.
## 26.3 Definition of done
Requirement ID and acceptance criteria linked to implementation.

Domain model, API and authorization implemented with migration.

Unit/integration/contract/E2E tests appropriate to risk.

Audit, idempotency, observability and error handling implemented.

Offline behaviour defined and tested where enabled.

Documentation, API schema and operator guidance updated.

Code reviewed and security implications assessed.

No unrelated scope or unapproved dependency introduced.
# 27. IMPLEMENTATION ROADMAP


| **Phase** | **Scope** | **Exit condition** |
| --- | --- | --- |
| 0 — Engineering foundation | Repo, CI, environments, coding standards, Next/Django skeleton, PostgreSQL, tenant context, migrations, observability, ADRs, security baseline. | Fresh environment reproducible; CI and tenant-isolation foundation proven. |
| 1 — Platform core | Tenant/org hierarchy, identity, permissions/scopes, org CMS, audit, documents, forms, workflow, notifications, module entitlements. | Customer configures organization, roles, policies, forms and approvals without code changes. |
| 2 — Operational execution | Requests, finance request/commitment, procurement, suppliers, receipts, inventory, budget controls, basic cash/payment records. | End-to-end procurement-to-stock and request lifecycles work. |
| 3 — Finance integrity | Double-entry GL, AP/AR, advances, liquidation, refunds/reimbursements, cash/bank/mobile money, reconciliation and close. | Advance/procurement flows produce balanced traceable financial outcomes. |
| 4 — Enterprise resources | Assets, maintenance, workforce, travel, fleet, logistics, contracts and projects/grants. | Cross-domain accountability and project/funder reporting work. |
| 5 — Field/offline/integrations | PWA offline workspace, sync protocol, conflicts, provider adapters, MRA EIS only where verified/certified. | Offline flows pass tests; external connectors reconcile safely. |
| 6 — Intelligence, scale and deployment breadth | Advanced analytics, dedicated/customer-hosted/hybrid profiles, DR automation, SSO and enterprise operations. | All deployment profiles meet security, upgrade, backup and recovery acceptance. |
Offline foundations, tenant isolation, audit, configuration versioning and integration boundaries belong in Phase 0/1. Full synchronization is phased, but cannot be bolted onto an incompatible architecture.
# 28. MIGRATION AND CUSTOMER ONBOARDING
Provision tenant, legal entities, hierarchy, users, roles, sites, warehouses, projects, suppliers, items, opening balances, assets and configuration.

Provide spreadsheet import templates with validation, preview, duplicate detection, mapping, error report and approval before commit.

Opening stock, cash/bank balances, receivables/payables, advances and assets require source date, valuation basis, approval and reconciliation evidence.

Imports are idempotent or protected from duplicate execution; record batch ID and source file hash.

Provide documented data export and tenant offboarding with retention/legal hold and verified deletion where lawful.
# 29. OPERATIONS, MONITORING AND DISASTER RECOVERY
Health/readiness endpoints for web, API, DB, Redis, workers, storage, scheduler and integration queues.

Structured logs with correlation IDs; metrics for latency, errors, queue depth, sync lag, failed jobs, DB health and storage.

Alerts for backup/restore failure, certificate expiry, suspicious access, tenant boundary violations, worker backlog, sync failures and integration outage.

Central secrets, patching, vulnerability management, capacity planning and release tracking.

Tenant-safe support console with scoped diagnostics and audited support sessions.

Back up PostgreSQL with point-in-time recovery appropriate to tier, object storage with versioning/replication where available, configuration and deployment manifests. Encrypt backups, restrict access, document retention and test restores. Define RPO/RTO by service tier; a successful backup job is not proof of recoverability.

Incident response includes severity, escalation, containment, evidence preservation, customer communication, recovery validation, post-incident review and corrective actions. Cross-tenant exposure, unauthorized financial posting, data loss and privileged-access compromise are highest priority.
# 30. RISKS AND MITIGATIONS


| **Risk** | **Mitigation** |
| --- | --- |
| Scope overwhelms bootstrapped delivery | Architect complete target; phase vertical slices; do not build all modules simultaneously. |
| Offline conflicts corrupt data | Domain-specific sync, server authority, idempotency, event history and exception queues. |
| Weak tenant isolation | RLS + service authorization, constraints, automated attack tests and review. |
| Unsafe configurable CMS | Versioning, maker-checker, effective dates, simulation, snapshots and audit. |
| Incorrect finance postings | Double-entry invariants, mapping approval, period controls, reconciliation and accounting validation. |
| Procurement control bypass | Policy-driven sourcing, receipt/payment states, matching, exception and audit file. |
| Customer forks | Configuration/extensions; no routine code forks; compatibility policy. |
| Provider API unavailable | Adapters, import/export fallback and explicit compatibility claims. |
| Premature microservices | Modular monolith and evidence-based extraction ADR. |
| Unsupported compliance claims | Jurisdiction-specific legal, tax, accounting and data-protection review. |
# 31. EXTERNAL VALIDATION ITEMS
These are not architectural omissions; they require customer, professional or provider validation before being represented as universally supported:

Malawi statutory accounting, tax, VAT, withholding and e-invoicing obligations, including current MRA EIS onboarding/test/certification.

Bank, Airtel Money and TNM Mpamba API access, agreements, settlement formats, fees and reconciliation.

Customer procurement regulations, donor rules, approval thresholds, allowable costs and retention.

Legal basis, retention, breach handling and controller/processor obligations under applicable data-protection law.

Accounting treatment for advances, staff receivables, grants, donated assets, depreciation, impairment, foreign currency and project cost allocation.

Customer-hosted/hybrid responsibilities, network design, data residency and support agreements.

Availability, performance, RPO/RTO and support SLA targets by deployment tier.
# 32. INITIAL ARCHITECTURE DECISION REGISTER


| **ADR** | **Decision** | **Status** |
| --- | --- | --- |
| 001 | Modular monolith; explicit domain boundaries; no microservices initially. | Accepted |
| 002 | Four deployment models; centralized multi-tenant SaaS default. | Accepted |
| 003 | Tenant isolation in application and PostgreSQL RLS; all paths tested. | Accepted |
| 004 | PWA offline workspace, durable outbox and server-authoritative sync. | Accepted |
| 005 | Domain-specific conflict policies; no last-write-wins for finance/approval/stock/custody. | Accepted |
| 006 | Double-entry finance; posted entries immutable and corrected by reversal. | Accepted |
| 007 | Advance and liquidation lifecycle is first-class finance capability. | Accepted |
| 008 | Procurement supports receipt-before-payment and approved prepayment/deposit flows. | Accepted |
| 009 | Organization CMS controls rates, allowances, workflows, forms and operating configuration. | Accepted |
| 010 | Assets include assignment/custody, verification, maintenance and disposal lifecycle. | Accepted |
| 011 | Transactional outbox and idempotent event consumers. | Accepted |
| 012 | Next.js/React/TypeScript/Tailwind + Django/DRF + PostgreSQL baseline. | Accepted |
| 013 | AI-agent capabilities excluded here; secure APIs/events remain available for future integration. | Scope boundary |
# 33. ARCHITECTURAL ACCEPTANCE CHECKLIST
Tenant can be provisioned and configured without code changes.

Multiple organizations, sites, departments, projects, cost centres and warehouses are represented.

Role, permission, scope, workflow assignment and SoD are enforced server-side.

Rate/policy change affects future transactions without rewriting historical records.

Procurement supports receipt-before-payment and approved prepayment, partial receipts and payments.

Staff advance can be requested, approved, disbursed, liquidated, refunded/reimbursed, reconciled and closed.

Every posted journal balances; posted finance/stock events cannot be destructively edited.

Asset can be acquired, tagged, assigned, transferred, returned, verified, maintained and disposed.

Offline commands/attachments survive restart, synchronize idempotently and resume linked processes.

Critical conflicts are surfaced, never silently overwritten.

Tenant isolation holds across APIs, database, files, cache, search, exports, workers, analytics and support.

All four deployment models use same product release and documented upgrade process.

End-to-end tests demonstrate core workflows with retained evidence.
# 34. FINAL ENGINEERING DIRECTIVE
This architecture is the baseline from which MOVA development begins. The next engineering activity is to translate it into a controlled repository implementation plan, ADR set, domain model and vertical-slice backlog. Do not restart product brainstorming or produce a separate design pack before development.

Start with the platform foundation and a thin end-to-end slice proving tenant isolation, organization configuration, identity, permissions, workflow, audit, document handling and transaction references. Then build connected operational flows, not disconnected module screens. Finance, procurement, inventory, liquidation and assets must share traceable references and validated domain contracts.

Where implementation detail is unresolved, record an ADR and select the simplest secure, maintainable option consistent with this architecture. Where policy varies by customer, configure it with versioning and safeguards. Any action affecting money, stock, approvals, assets or tenant security requires explicit invariants, audit events and automated tests.

MOVA must be ambitious in capability, disciplined in implementation and measurable in operational value.
# APPENDIX A — CORE TRANSACTION STATES


| **Object** | **Representative lifecycle** |
| --- | --- |
| Request | Draft → Submitted → In Review → Approved / Rejected / Returned → Resubmitted → Completed / Cancelled |
| Requisition | Draft → Submitted → Approved → Sourcing → Awarded → PO Issued → Closed / Cancelled |
| Purchase order | Draft → Approved → Issued → Partially Received → Fully Received → Partially Invoiced → Partially Paid → Closed |
| Goods receipt | Draft → Submitted → Inspected → Accepted / Partial / Rejected → Posted |
| Supplier invoice | Captured → Validated → Matched / Exception → Approved → Posted → Partially Paid → Paid / Reversed |
| Advance | Draft → Submitted → Approved → Disbursed → Open → Liquidation Submitted → Review → Partial/Full Liquidation → Refund/Reimbursement Due → Closed |
| Journal | Draft → Validated → Approved (if configured) → Posted → Reversed by linked journal |
| Stock count | Planned → In Progress → Submitted → Variance Review → Approved → Adjustments Posted → Closed |
| Asset assignment | Prepared → Issued → Acknowledged → Active Custody → Transfer/Return → Received/Returned → Closed |
| Offline command | Local Draft → Queued → Syncing → Accepted / Rejected / Conflict → Resolved |
# APPENDIX B — GLOSSARY


| **Term** | **Meaning** |
| --- | --- |
| Tenant | Commercial/security boundary for a customer environment. |
| Organization | Legal or operational entity within a tenant. |
| Scope | Data boundary such as department, site, project or warehouse. |
| Commitment/encumbrance | Approved future spending obligation; not necessarily an accounting expense yet. |
| Advance/imprest | Funds disbursed before final eligible expenditure is evidenced and settled. |
| Liquidation | Formal retirement of an advance through reviewed expenditure evidence, refund or additional reimbursement. |
| Goods receipt | Record of goods delivered and accepted/rejected against an order. |
| Service confirmation | Evidence that contracted service or milestone was delivered/accepted. |
| Three-way match | Comparison of PO, goods receipt and supplier invoice. |
| Prepayment | Payment before goods/services are fully received, controlled as advance/prepayment until applied. |
| Custody | Accountable possession/control of assigned asset by person or location. |
| Outbox | Durable queue of commands/events awaiting processing or delivery. |
| Idempotency | Replaying same command does not create duplicate business effect. |
| RLS | PostgreSQL Row-Level Security used as additional data isolation control. |
| ADR | Architecture Decision Record documenting a technical decision and consequences. |
# APPENDIX C — CHANGE HISTORY


| **Version** | **Date** | **Summary** |
| --- | --- | --- |
| 0.1 | August 2026 | Initial MOVA PRD and actor/permission specifications. |
| 2.0 | 04 December 2026 | Consolidated architecture: finance/liquidation, flexible procurement, organization CMS, assets, offline-first sync, four hosting models, security, data, integration, testing, operations and delivery governance. |
END OF DOCUMENT
