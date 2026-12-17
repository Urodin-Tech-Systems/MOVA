"use client";

import { useEffect, useState } from "react";

import AppShell from "@/components/app-shell";
import RequireAuth from "@/components/require-auth";
import { useSession } from "@/components/session-provider";
import type { ContextSelectors } from "@/lib/auth-client";
import { fetchPermissionCatalog, fetchRoleAssignments, fetchRoles } from "@/lib/authorization";
import type { OrgRole, PermissionCatalogEntry, RoleAssignmentRecord } from "@/lib/authorization";
import {
  DelegationRequestError,
  acceptDelegationGrant,
  createDelegationGrant,
  fetchDelegationGrants,
  reactivateDelegationGrant,
  revokeDelegationGrant,
  suspendDelegationGrant,
  withdrawDelegationGrant,
} from "@/lib/delegation";
import type { DelegationGrantRecord } from "@/lib/delegation";
import { fetchMembers, fetchUnits } from "@/lib/structure";
import type { OrgMember, OrgUnit } from "@/lib/structure";

const inputClass =
  "mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";
const labelClass = "block text-sm font-medium";
const buttonClass =
  "rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-slate-100 dark:text-slate-900";
const smallButtonClass =
  "rounded-md border border-slate-300 px-3 py-1 text-xs font-medium disabled:opacity-50 dark:border-slate-700";
const panelClass =
  "space-y-3 rounded-md border border-slate-200 p-4 dark:border-slate-700";

const LIFECYCLE_LABELS: Record<string, string> = {
  awaiting_acceptance: "Awaiting acceptance",
  awaiting_governance: "Awaiting governance approval",
  awaiting_both: "Awaiting acceptance and governance approval",
  governance_rejected: "Governance rejected",
  governance_cancelled: "Governance cancelled",
  governance_apply_failed: "Governance apply failed",
  awaiting_effective: "Awaiting effective date",
  awaiting_activation: "Awaiting activation",
  active: "Active",
  suspended: "Suspended",
  revoked: "Revoked",
  expired: "Expired",
  withdrawn: "Withdrawn",
  pending: "Pending",
};

export function lifecycleLabel(grant: DelegationGrantRecord): string {
  return LIFECYCLE_LABELS[grant.lifecycle_state] ?? grant.lifecycle_state;
}

function scopeLabel(grant: DelegationGrantRecord): string {
  if (grant.scope.type === "unit") return `Unit ${grant.scope.unit_code ?? grant.scope.unit_id}`;
  if (grant.scope.type === "organization") return "Organization";
  return "Tenant";
}

export default function DelegationsPage() {
  return (
    <RequireAuth>
      <AppShell>
        <DelegationsContent />
      </AppShell>
    </RequireAuth>
  );
}

type PendingAction = { grant: DelegationGrantRecord; verb: "suspend" | "revoke" | "withdraw" };

function DelegationsContent() {
  const { session, selectors } = useSession();
  const permissions = new Set(session?.permissions ?? []);
  const canManage = permissions.has("authorization.delegation.manage");
  const currentUserId = session?.user?.id ?? "";

  const sel: ContextSelectors = {
    tenantId: selectors.tenantId ?? session?.active_tenant?.id ?? undefined,
    organizationId: selectors.organizationId ?? session?.active_organization?.id ?? undefined,
  };

  const [grants, setGrants] = useState<DelegationGrantRecord[]>([]);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [units, setUnits] = useState<OrgUnit[]>([]);
  const [assignments, setAssignments] = useState<RoleAssignmentRecord[]>([]);
  const [roles, setRoles] = useState<OrgRole[]>([]);
  const [catalog, setCatalog] = useState<PermissionCatalogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [pendingAction, setPendingAction] = useState<PendingAction | null>(null);
  const [actionReason, setActionReason] = useState("");

  // Create form
  const [recipientId, setRecipientId] = useState("");
  const [sourceAssignmentId, setSourceAssignmentId] = useState("");
  const [scopeType, setScopeType] = useState("organization");
  const [unitId, setUnitId] = useState("");
  const [selectedCodes, setSelectedCodes] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  const [expiresAt, setExpiresAt] = useState("");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [grantList, memberList, unitList, assignmentList, roleList, cat] =
          await Promise.all([
            fetchDelegationGrants(sel, statusFilter ? { status: statusFilter } : undefined),
            fetchMembers(sel).catch(() => [] as OrgMember[]),
            fetchUnits(sel).catch(() => [] as OrgUnit[]),
            fetchRoleAssignments(sel).catch(() => [] as RoleAssignmentRecord[]),
            fetchRoles(sel).catch(() => [] as OrgRole[]),
            fetchPermissionCatalog(sel).catch(() => [] as PermissionCatalogEntry[]),
          ]);
        if (cancelled) return;
        setGrants(grantList);
        setMembers(memberList);
        setUnits(unitList.filter((u) => u.status === "active"));
        setAssignments(assignmentList.filter((a) => a.user_id === currentUserId));
        setRoles(roleList);
        setCatalog(cat.filter((c) => !c.is_platform));
        setError(null);
        setLoading(false);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof DelegationRequestError ? err.message : "Could not load delegations.",
        );
        setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel.tenantId, sel.organizationId, reloadKey, statusFilter]);

  const selected = grants.find((g) => g.id === selectedId) ?? null;
  const selectedAssignment = assignments.find((a) => a.id === sourceAssignmentId) ?? null;
  const selectedRole = selectedAssignment
    ? roles.find((r) => r.id === selectedAssignment.role_id) ?? null
    : null;
  const availableCodes = selectedRole?.permission_codes ?? [];
  const sensitiveSelected = selectedCodes.filter(
    (c) => catalog.find((e) => e.code === c)?.is_sensitive,
  );

  function toggleCode(code: string, on: boolean) {
    setSelectedCodes((prev) =>
      on ? [...new Set([...prev, code])] : prev.filter((c) => c !== code),
    );
  }

  async function runBusy(fn: () => Promise<DelegationGrantRecord>, ok: string) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setMessage(ok);
      setPendingAction(null);
      setActionReason("");
      setReloadKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof DelegationRequestError ? err.message : "The action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function onCreate() {
    const member = members.find((m) => m.id === recipientId);
    if (!member) {
      setError("Choose a recipient.");
      return;
    }
    if (!sourceAssignmentId || selectedCodes.length === 0 || !reason.trim() || !expiresAt) {
      setError("Choose a source assignment and at least one permission, a reason, and an expiry.");
      return;
    }
    if (scopeType === "unit" && !unitId) {
      setError("Choose a unit for a unit-scoped delegation.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await createDelegationGrant(sel, {
        recipient_membership_id: member.membership_id ?? member.id,
        source_assignment_id: sourceAssignmentId,
        scope_type: scopeType,
        organization_id: scopeType === "tenant" ? null : sel.organizationId ?? null,
        unit_id: scopeType === "unit" ? unitId : null,
        permission_codes: selectedCodes,
        reason: reason.trim(),
        expires_at: new Date(expiresAt).toISOString(),
      });
      setMessage(
        created.has_sensitive_permissions
          ? "Sensitive delegation submitted for Tier-2 governance. It also needs recipient acceptance before it can activate."
          : "Delegation grant created. It activates once the recipient accepts.",
      );
      setSelectedCodes([]);
      setReason("");
      setExpiresAt("");
      setReloadKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof DelegationRequestError ? err.message : "Could not create the grant.");
    } finally {
      setBusy(false);
    }
  }

  const actingForMe = (g: DelegationGrantRecord) => g.recipient_id === currentUserId;
  const canAccept = (g: DelegationGrantRecord) =>
    actingForMe(g) && g.status === "pending" && !g.accepted_at;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Delegations</h1>
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Explicit, time-bounded delegated authority. Standard grants need recipient
          acceptance; sensitive grants additionally need Tier-2 governance approval.
          Neither substitutes for the other.
        </p>
      </div>

      {error ? (
        <p role="alert" className="rounded-md bg-rose-50 p-3 text-sm text-rose-800 dark:bg-rose-950 dark:text-rose-200">
          {error}
        </p>
      ) : null}
      {message ? (
        <p role="status" className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">
          {message}
        </p>
      ) : null}

      {canManage ? (
        <section className={panelClass} aria-label="Create delegation grant">
          <h2 className="font-medium">Create delegation grant</h2>
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <label className={labelClass} htmlFor="recipient">Recipient</label>
              <select id="recipient" className={inputClass} value={recipientId} onChange={(e) => setRecipientId(e.target.value)}>
                <option value="">Select recipient</option>
                {members
                  .filter((m) => m.id !== currentUserId)
                  .map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.email}
                    </option>
                  ))}
              </select>
            </div>
            <div>
              <label className={labelClass} htmlFor="source">Your source assignment</label>
              <select id="source" className={inputClass} value={sourceAssignmentId} onChange={(e) => { setSourceAssignmentId(e.target.value); setSelectedCodes([]); }}>
                <option value="">Select assignment</option>
                {assignments.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.role_code} ({a.scope.type}
                    {a.scope.unit_code ? ` ${a.scope.unit_code}` : ""}) — {a.status}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className={labelClass} htmlFor="scopeType">Scope</label>
              <select id="scopeType" className={inputClass} value={scopeType} onChange={(e) => setScopeType(e.target.value)}>
                <option value="tenant">Tenant</option>
                <option value="organization">Organization</option>
                <option value="unit">Unit</option>
              </select>
            </div>
            {scopeType === "unit" ? (
              <div>
                <label className={labelClass} htmlFor="unit">Unit</label>
                <select id="unit" className={inputClass} value={unitId} onChange={(e) => setUnitId(e.target.value)}>
                  <option value="">Select unit</option>
                  {units.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.code} — {u.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
            <div>
              <label className={labelClass} htmlFor="expiresAt">Expires</label>
              <input id="expiresAt" type="datetime-local" className={inputClass} value={expiresAt} onChange={(e) => setExpiresAt(e.target.value)} />
            </div>
            <div>
              <label className={labelClass} htmlFor="reason">Reason</label>
              <input id="reason" className={inputClass} value={reason} onChange={(e) => setReason(e.target.value)} />
            </div>
          </div>
          <fieldset>
            <legend className={labelClass}>Permissions (explicit subset)</legend>
            {availableCodes.length === 0 ? (
              <p className="text-sm text-slate-500">Choose a source assignment to see its permissions.</p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {availableCodes.map((code) => {
                  const entry = catalog.find((c) => c.code === code);
                  return (
                    <label key={code} className="flex items-center gap-1 text-sm">
                      <input
                        type="checkbox"
                        aria-label={code}
                        checked={selectedCodes.includes(code)}
                        onChange={(e) => toggleCode(code, e.target.checked)}
                      />
                      {code}
                      {entry?.is_sensitive ? " (sensitive)" : ""}
                    </label>
                  );
                })}
              </div>
            )}
          </fieldset>
          {sensitiveSelected.length > 0 ? (
            <p role="status" className="text-sm text-amber-700 dark:text-amber-300">
              Sensitive permissions selected ({sensitiveSelected.join(", ")}): Tier-2
              governance approval will be required in addition to acceptance.
            </p>
          ) : null}
          <button type="button" className={buttonClass} disabled={busy} onClick={() => void onCreate()}>
            Create grant
          </button>
        </section>
      ) : null}

      <section className={panelClass} aria-label="Delegation grants">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h2 className="font-medium">Grants</h2>
          <div>
            <label className={labelClass} htmlFor="statusFilter">Status</label>
            <select id="statusFilter" className={inputClass} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">All</option>
              <option value="pending">Pending</option>
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
              <option value="revoked">Revoked</option>
              <option value="expired">Expired</option>
              <option value="withdrawn">Withdrawn</option>
            </select>
          </div>
        </div>
        {loading ? (
          <p role="status" className="text-sm text-slate-500">Loading delegations…</p>
        ) : grants.length === 0 ? (
          <p className="text-sm text-slate-500">No delegation grants found.</p>
        ) : (
          <ul className="space-y-2">
            {grants.map((g) => (
              <li key={g.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 p-3 dark:border-slate-700">
                <button
                  type="button"
                  className="text-left"
                  aria-label={`View grant from ${g.delegator_email ?? g.delegator_id} to ${g.recipient_email ?? g.recipient_id}`}
                  onClick={() => setSelectedId(g.id)}
                >
                  <span className="block text-sm font-medium">
                    {g.delegator_email ?? g.delegator_id} → {g.recipient_email ?? g.recipient_id}
                  </span>
                  <span className="block text-xs text-slate-500">
                    {scopeLabel(g)} · {g.permission_codes.join(", ")} · expires {g.expires_at ?? "—"}
                  </span>
                </button>
                <span className="flex items-center gap-2">
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs dark:bg-slate-800">
                    {lifecycleLabel(g)}
                  </span>
                  {g.has_sensitive_permissions ? (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800 dark:bg-amber-900 dark:text-amber-200">
                      Sensitive
                    </span>
                  ) : null}
                  {canAccept(g) ? (
                    <button
                      type="button"
                      className={smallButtonClass}
                      disabled={busy}
                      onClick={() => void runBusy(() => acceptDelegationGrant(sel, g.id, g.version), "Grant accepted.")}
                    >
                      Accept
                    </button>
                  ) : null}
                  {actingForMe(g) && ["pending", "active", "suspended"].includes(g.status) ? (
                    <button
                      type="button"
                      className={smallButtonClass}
                      disabled={busy}
                      onClick={() => { setPendingAction({ grant: g, verb: "withdraw" }); setActionReason(""); }}
                    >
                      Withdraw
                    </button>
                  ) : null}
                  {canManage && g.status === "active" ? (
                    <button
                      type="button"
                      className={smallButtonClass}
                      disabled={busy}
                      onClick={() => { setPendingAction({ grant: g, verb: "suspend" }); setActionReason(""); }}
                    >
                      Suspend
                    </button>
                  ) : null}
                  {canManage && g.status === "suspended" ? (
                    <button
                      type="button"
                      className={smallButtonClass}
                      disabled={busy}
                      onClick={() => void runBusy(() => reactivateDelegationGrant(sel, g.id, g.version), "Grant reactivated.")}
                    >
                      Reactivate
                    </button>
                  ) : null}
                  {canManage && ["pending", "active", "suspended"].includes(g.status) ? (
                    <button
                      type="button"
                      className={smallButtonClass}
                      disabled={busy}
                      onClick={() => { setPendingAction({ grant: g, verb: "revoke" }); setActionReason(""); }}
                    >
                      Revoke
                    </button>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {pendingAction ? (
        <section className={panelClass} aria-label="Confirm delegation action">
          <h2 className="font-medium">
            Confirm {pendingAction.verb}
          </h2>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            {pendingAction.grant.delegator_email} → {pendingAction.grant.recipient_email} (
            {lifecycleLabel(pendingAction.grant)})
          </p>
          <div>
            <label className={labelClass} htmlFor="actionReason">Reason</label>
            <input id="actionReason" className={inputClass} value={actionReason} onChange={(e) => setActionReason(e.target.value)} />
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              className={buttonClass}
              disabled={busy || (pendingAction.verb !== "withdraw" && !actionReason.trim())}
              onClick={() => {
                const g = pendingAction.grant;
                if (pendingAction.verb === "suspend") {
                  void runBusy(() => suspendDelegationGrant(sel, g.id, actionReason.trim(), g.version), "Grant suspended.");
                } else if (pendingAction.verb === "revoke") {
                  void runBusy(() => revokeDelegationGrant(sel, g.id, actionReason.trim(), g.version), "Grant revoked.");
                } else {
                  void runBusy(() => withdrawDelegationGrant(sel, g.id, actionReason.trim()), "Grant withdrawn.");
                }
              }}
            >
              Confirm {pendingAction.verb}
            </button>
            <button type="button" className={smallButtonClass} disabled={busy} onClick={() => setPendingAction(null)}>
              Cancel
            </button>
          </div>
        </section>
      ) : null}

      {selected ? (
        <section className={panelClass} aria-label="Grant detail">
          <h2 className="font-medium">Grant detail</h2>
          <dl className="grid gap-2 text-sm md:grid-cols-2">
            <div><dt className="text-slate-500">State</dt><dd>{lifecycleLabel(selected)} ({selected.status})</dd></div>
            <div><dt className="text-slate-500">Delegator</dt><dd>{selected.delegator_email ?? selected.delegator_id}</dd></div>
            <div><dt className="text-slate-500">Recipient</dt><dd>{selected.recipient_email ?? selected.recipient_id}</dd></div>
            <div><dt className="text-slate-500">Scope</dt><dd>{scopeLabel(selected)}</dd></div>
            <div><dt className="text-slate-500">Permissions</dt><dd>{selected.permission_codes.join(", ")}</dd></div>
            <div><dt className="text-slate-500">Sensitive</dt><dd>{selected.has_sensitive_permissions ? selected.sensitive_permission_codes.join(", ") : "No"}</dd></div>
            <div><dt className="text-slate-500">Effective from</dt><dd>{selected.effective_from ?? "—"}</dd></div>
            <div><dt className="text-slate-500">Expires</dt><dd>{selected.expires_at ?? "—"}</dd></div>
            <div><dt className="text-slate-500">Accepted</dt><dd>{selected.accepted_at ? `${selected.accepted_by_id} at ${selected.accepted_at}` : "Not yet"}</dd></div>
            <div>
              <dt className="text-slate-500">Governance</dt>
              <dd>
                {selected.governance_change_id
                  ? `Change ${selected.governance_change_id} — ${selected.governance_status ?? "pending"}${selected.governance_approved_at ? `, approved at ${selected.governance_approved_at}` : ""}`
                  : "Not required"}
              </dd>
            </div>
            <div><dt className="text-slate-500">Suspended</dt><dd>{selected.suspended_at ? `${selected.suspended_by_id} at ${selected.suspended_at}` : "—"}</dd></div>
            <div><dt className="text-slate-500">Revoked</dt><dd>{selected.revoked_at ? `${selected.revoked_by_id} at ${selected.revoked_at}` : "—"}</dd></div>
            <div><dt className="text-slate-500">Status reason</dt><dd>{selected.status_reason || "—"}</dd></div>
            <div><dt className="text-slate-500">Reason</dt><dd>{selected.reason}</dd></div>
            <div><dt className="text-slate-500">Version</dt><dd>{selected.version}</dd></div>
          </dl>
          <p className="text-xs text-slate-500">
            Tier-2 decisions are made in the governance queue on the Roles &amp; assignments page.
          </p>
        </section>
      ) : null}
    </div>
  );
}
