"use client";

import { useEffect, useState } from "react";

import AppShell from "@/components/app-shell";
import RequireAuth from "@/components/require-auth";
import { useSession } from "@/components/session-provider";
import type { ContextSelectors } from "@/lib/auth-client";
import {
  AuthorizationRequestError,
  archiveRole,
  createRole,
  createRoleAssignment,
  decideGovernanceChange,
  fetchEffectiveAccess,
  fetchGovernanceChanges,
  fetchPermissionCatalog,
  fetchRoleAssignments,
  fetchRoles,
  renameRole,
  revokeRoleAssignment,
  suspendRoleAssignment,
  updateRolePermissions,
} from "@/lib/authorization";
import type {
  EffectiveAccessResult,
  GovernanceChangeRecord,
  OrgRole,
  PermissionCatalogEntry,
  RoleAssignmentRecord,
} from "@/lib/authorization";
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

export default function RolesPage() {
  return (
    <RequireAuth>
      <AppShell>
        <RolesContent />
      </AppShell>
    </RequireAuth>
  );
}

function RolesContent() {
  const { session, selectors } = useSession();
  const permissions = new Set(session?.permissions ?? []);
  const canRead = permissions.has("authorization.role.read");
  const canManage = permissions.has("authorization.role.manage");
  const canAssignRead = permissions.has("authorization.assignment.read");
  const canAssignManage = permissions.has("authorization.assignment.manage");
  const currentUserId = session?.user?.id ?? "";

  const sel: ContextSelectors = {
    tenantId: selectors.tenantId ?? session?.active_tenant?.id ?? undefined,
    organizationId: selectors.organizationId ?? session?.active_organization?.id ?? undefined,
  };

  const [roles, setRoles] = useState<OrgRole[]>([]);
  const [catalog, setCatalog] = useState<PermissionCatalogEntry[]>([]);
  const [assignments, setAssignments] = useState<RoleAssignmentRecord[]>([]);
  const [changes, setChanges] = useState<GovernanceChangeRecord[]>([]);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [units, setUnits] = useState<OrgUnit[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  // Role create
  const [newCode, setNewCode] = useState("");
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newPerms, setNewPerms] = useState<string[]>([]);
  const [newReason, setNewReason] = useState("");
  // Selected role edit
  const [selectedId, setSelectedId] = useState("");
  const [editName, setEditName] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editPerms, setEditPerms] = useState<string[]>([]);
  const [editReason, setEditReason] = useState("");
  // Assignment create
  const [assignMemberId, setAssignMemberId] = useState("");
  const [assignRoleId, setAssignRoleId] = useState("");
  const [assignScope, setAssignScope] = useState("unit");
  const [assignUnitId, setAssignUnitId] = useState("");
  const [assignReason, setAssignReason] = useState("");
  // Effective access
  const [eaUserId, setEaUserId] = useState("");
  const [eaPermission, setEaPermission] = useState("");
  const [eaUnitId, setEaUnitId] = useState("");
  const [eaResult, setEaResult] = useState<EffectiveAccessResult | null>(null);

  useEffect(() => {
    if (!canRead) return;
    let cancelled = false;
    (async () => {
      try {
        const [roleList, cat, memberList, unitList] = await Promise.all([
          fetchRoles(sel),
          fetchPermissionCatalog(sel),
          fetchMembers(sel).catch(() => [] as OrgMember[]),
          fetchUnits(sel).catch(() => [] as OrgUnit[]),
        ]);
        if (cancelled) return;
        setRoles(roleList);
        setCatalog(cat.filter((c) => !c.is_platform));
        setMembers(memberList);
        setUnits(unitList);
        if (canAssignRead) {
          const [a, g] = await Promise.all([
            fetchRoleAssignments(sel).catch(() => [] as RoleAssignmentRecord[]),
            fetchGovernanceChanges(sel).catch(() => [] as GovernanceChangeRecord[]),
          ]);
          if (cancelled) return;
          setAssignments(a);
          setChanges(g);
        }
        setError(null);
        setLoading(false);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof AuthorizationRequestError ? err.message : "Could not load roles.",
        );
        setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canRead, canAssignRead, sel.tenantId, sel.organizationId, reloadKey]);

  const selected = roles.find((r) => r.id === selectedId) ?? null;

  function selectRole(role: OrgRole) {
    setSelectedId(role.id);
    setEditName(role.name);
    setEditDesc(role.description);
    setEditPerms([...role.permission_codes]);
    setEditReason("");
  }

  async function act(fn: () => Promise<unknown>, success: string) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await fn();
      const status = (result as { status?: string } | null)?.status;
      setMessage(
        status === "pending" ? "Tier-2 proposal created; awaiting an independent checker." : success,
      );
      setReloadKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof AuthorizationRequestError ? err.message : "The action failed.");
    } finally {
      setBusy(false);
    }
  }

  function toggle(list: string[], setter: (v: string[]) => void, code: string, on: boolean) {
    setter(on ? [...new Set([...list, code])] : list.filter((c) => c !== code));
  }

  if (!canRead) {
    return (
      <section className="space-y-3">
        <h1 className="text-2xl font-semibold">Roles &amp; assignments</h1>
        <p>Your account does not have permission to read roles.</p>
      </section>
    );
  }

  return (
    <section className="space-y-8">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold">Roles &amp; assignments</h1>
        <p className="text-sm text-slate-500">
          Unit scopes, per-permission inheritance (set by the platform, never editable here) and
          Tier-2 maker-checker for sensitive access. Revocation is always immediate. Reporting
          lines never grant access.
        </p>
        {error ? (
          <p role="alert" className="text-sm font-medium text-red-600">
            {error}
          </p>
        ) : null}
        {message ? (
          <p role="status" className="text-sm font-medium text-emerald-600">
            {message}
          </p>
        ) : null}
        {loading ? <p>Loading roles…</p> : null}
      </div>

      <div>
        <h2 className="mb-2 text-lg font-medium">Roles</h2>
        {roles.length === 0 && !loading ? (
          <p className="text-sm text-slate-500">No roles recorded.</p>
        ) : (
          <ul className="space-y-2">
            {roles.map((r) => (
              <li key={r.id} className="text-sm">
                <button
                  type="button"
                  className="font-medium underline-offset-2 hover:underline"
                  onClick={() => selectRole(r)}
                >
                  {r.name} ({r.code})
                </button>{" "}
                <span className="text-slate-500">
                  {r.status}
                  {r.is_system ? " · system" : ""} · v{r.version ?? 1} ·{" "}
                  {r.permission_codes.length} permission(s)
                </span>
                {r.permissions && r.permissions.length > 0 ? (
                  <span className="mt-1 block">
                    {r.permissions.map((p) => (
                      <span
                        key={p.code}
                        className="mr-1 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-xs dark:bg-slate-800"
                      >
                        {p.code} · inheritance: {p.inheritance}
                        {p.is_sensitive ? " · sensitive" : ""}
                      </span>
                    ))}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>

      {canManage ? (
        <>
          <form
            className={panelClass}
            onSubmit={(e) => {
              e.preventDefault();
              void act(
                () =>
                  createRole(sel, {
                    code: newCode,
                    name: newName,
                    description: newDesc,
                    permission_codes: newPerms,
                    reason: newReason,
                    organization_id: sel.organizationId ?? null,
                  }),
                "Role created.",
              );
            }}
          >
            <h2 className="text-lg font-medium">Create role</h2>
            <label className={labelClass}>
              Code
              <input
                required
                className={inputClass}
                value={newCode}
                onChange={(e) => setNewCode(e.target.value)}
              />
            </label>
            <label className={labelClass}>
              Name
              <input
                required
                className={inputClass}
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
              />
            </label>
            <label className={labelClass}>
              Description
              <input
                className={inputClass}
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
              />
            </label>
            <fieldset>
              <legend className={labelClass}>Permissions</legend>
              <p className="text-xs text-slate-500">
                Sensitive permissions require a reason and an independent checker (Tier-2).
              </p>
              <div className="mt-2 space-y-1">
                {catalog.map((c) => (
                  <label key={c.code} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={newPerms.includes(c.code)}
                      onChange={(e) => toggle(newPerms, setNewPerms, c.code, e.target.checked)}
                    />
                    <span>
                      {c.code} · inheritance: {c.inheritance ?? "none"}
                      {c.is_sensitive ? " · sensitive (Tier-2)" : ""}
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
            <label className={labelClass}>
              Reason (required for sensitive bundles)
              <input
                className={inputClass}
                value={newReason}
                onChange={(e) => setNewReason(e.target.value)}
              />
            </label>
            <button type="submit" className={buttonClass} disabled={busy}>
              Create role
            </button>
          </form>

          {selected ? (
            <div className={panelClass}>
              <h2 className="text-lg font-medium">
                {selected.name} <span className="text-sm text-slate-500">({selected.code})</span>
              </h2>
              {selected.is_system ? (
                <p className="text-sm text-slate-500">
                  System roles are bootstrap-managed and cannot be modified here.
                </p>
              ) : (
                <>
                  <form
                    className="flex flex-wrap items-end gap-3"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void act(
                        () =>
                          renameRole(sel, selected.id, {
                            name: editName,
                            description: editDesc,
                            expected_version: selected.version ?? 1,
                          }),
                        "Role updated.",
                      );
                    }}
                  >
                    <label className={labelClass}>
                      Name
                      <input
                        className={inputClass}
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                      />
                    </label>
                    <label className={labelClass}>
                      Description
                      <input
                        className={inputClass}
                        value={editDesc}
                        onChange={(e) => setEditDesc(e.target.value)}
                      />
                    </label>
                    <button type="submit" className={buttonClass} disabled={busy}>
                      Save name/description
                    </button>
                  </form>
                  <form
                    className="space-y-2"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void act(
                        () =>
                          updateRolePermissions(sel, selected.id, {
                            permission_codes: editPerms,
                            expected_version: selected.version ?? 1,
                            reason: editReason,
                          }),
                        "Permissions updated.",
                      );
                    }}
                  >
                    <fieldset>
                      <legend className={labelClass}>Permission bundle</legend>
                      <p className="text-xs text-slate-500">
                        Adding a sensitive permission creates a Tier-2 proposal; removals apply
                        immediately.
                      </p>
                      <div className="mt-2 space-y-1">
                        {catalog.map((c) => (
                          <label key={c.code} className="flex items-center gap-2 text-sm">
                            <input
                              type="checkbox"
                              checked={editPerms.includes(c.code)}
                              onChange={(e) =>
                                toggle(editPerms, setEditPerms, c.code, e.target.checked)
                              }
                            />
                            <span>
                              {c.code} · inheritance: {c.inheritance ?? "none"}
                              {c.is_sensitive ? " · sensitive (Tier-2)" : ""}
                            </span>
                          </label>
                        ))}
                      </div>
                    </fieldset>
                    <label className={labelClass}>
                      Reason (required for sensitive additions)
                      <input
                        className={inputClass}
                        value={editReason}
                        onChange={(e) => setEditReason(e.target.value)}
                      />
                    </label>
                    <button type="submit" className={buttonClass} disabled={busy}>
                      Save permissions
                    </button>
                  </form>
                  {selected.status === "active" ? (
                    <button
                      type="button"
                      className={smallButtonClass}
                      disabled={busy}
                      onClick={() =>
                        void act(
                          () => archiveRole(sel, selected.id, selected.version ?? 1),
                          "Role archived.",
                        )
                      }
                    >
                      Archive role
                    </button>
                  ) : null}
                </>
              )}
            </div>
          ) : (
            <p className="text-sm text-slate-500">Select a role to edit it.</p>
          )}
        </>
      ) : null}

      {canAssignRead ? (
        <>
          <div>
            <h2 className="mb-2 text-lg font-medium">Role assignments</h2>
            {assignments.length === 0 ? (
              <p className="text-sm text-slate-500">No assignments recorded.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {assignments.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center gap-2">
                    <span>
                      {a.user_email} → {a.role_code} · scope {a.scope.type}
                      {a.scope.unit_code ? ` (${a.scope.unit_code})` : ""} · {a.status}
                    </span>
                    {canAssignManage && a.status === "active" ? (
                      <>
                        <button
                          type="button"
                          className={smallButtonClass}
                          disabled={busy}
                          onClick={() =>
                            void act(
                              () => suspendRoleAssignment(sel, a.id),
                              "Assignment suspended.",
                            )
                          }
                        >
                          Suspend
                        </button>
                        <button
                          type="button"
                          className={smallButtonClass}
                          disabled={busy}
                          onClick={() =>
                            void act(
                              () => revokeRoleAssignment(sel, a.id),
                              "Assignment revoked immediately.",
                            )
                          }
                        >
                          Revoke
                        </button>
                      </>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {canAssignManage ? (
            <form
              className={panelClass}
              onSubmit={(e) => {
                e.preventDefault();
                const member = members.find((m) => m.id === assignMemberId);
                void act(
                  () =>
                    createRoleAssignment(sel, {
                      membership_id: member?.membership_id ?? assignMemberId,
                      role_id: assignRoleId,
                      scope_type: assignScope,
                      organization_id: sel.organizationId ?? null,
                      unit_id: assignScope === "unit" ? assignUnitId || null : null,
                      reason: assignReason,
                    }),
                  "Assignment created.",
                );
              }}
            >
              <h2 className="text-lg font-medium">Assign a role</h2>
              <label className={labelClass}>
                Member
                <select
                  required
                  className={inputClass}
                  value={assignMemberId}
                  onChange={(e) => setAssignMemberId(e.target.value)}
                >
                  <option value="">Select member…</option>
                  {members.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.email}
                    </option>
                  ))}
                </select>
              </label>
              <label className={labelClass}>
                Role
                <select
                  required
                  className={inputClass}
                  value={assignRoleId}
                  onChange={(e) => setAssignRoleId(e.target.value)}
                >
                  <option value="">Select role…</option>
                  {roles
                    .filter((r) => r.status === "active")
                    .map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name} ({r.code})
                      </option>
                    ))}
                </select>
              </label>
              <label className={labelClass}>
                Scope
                <select
                  className={inputClass}
                  value={assignScope}
                  onChange={(e) => setAssignScope(e.target.value)}
                >
                  <option value="unit">Unit</option>
                  <option value="organization">Organization</option>
                  <option value="tenant">Tenant</option>
                  <option value="self">Self</option>
                </select>
              </label>
              {assignScope === "unit" ? (
                <label className={labelClass}>
                  Unit
                  <select
                    required
                    className={inputClass}
                    value={assignUnitId}
                    onChange={(e) => setAssignUnitId(e.target.value)}
                  >
                    <option value="">Select unit…</option>
                    {units.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name} ({u.code})
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              <label className={labelClass}>
                Reason
                <input
                  className={inputClass}
                  value={assignReason}
                  onChange={(e) => setAssignReason(e.target.value)}
                />
              </label>
              <button type="submit" className={buttonClass} disabled={busy}>
                Create assignment
              </button>
            </form>
          ) : null}

          <form
            className={panelClass}
            onSubmit={(e) => {
              e.preventDefault();
              void act(async () => {
                const r = await fetchEffectiveAccess(sel, {
                  user_id: eaUserId,
                  permission: eaPermission || undefined,
                  unit_id: eaUnitId || undefined,
                });
                setEaResult(r);
                return r;
              }, "Effective access loaded.");
            }}
          >
            <h2 className="text-lg font-medium">Effective access (read-only)</h2>
            <label className={labelClass}>
              Member
              <select
                required
                className={inputClass}
                value={eaUserId}
                onChange={(e) => setEaUserId(e.target.value)}
              >
                <option value="">Select member…</option>
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.email}
                  </option>
                ))}
              </select>
            </label>
            <label className={labelClass}>
              Permission (optional)
              <select
                className={inputClass}
                value={eaPermission}
                onChange={(e) => setEaPermission(e.target.value)}
              >
                <option value="">All granted permissions</option>
                {catalog.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.code}
                  </option>
                ))}
              </select>
            </label>
            <label className={labelClass}>
              Target unit (optional)
              <select
                className={inputClass}
                value={eaUnitId}
                onChange={(e) => setEaUnitId(e.target.value)}
              >
                <option value="">No target unit</option>
                {units.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.code})
                  </option>
                ))}
              </select>
            </label>
            <button type="submit" className={buttonClass} disabled={busy}>
              Inspect effective access
            </button>
            {eaResult ? (
              <div className="space-y-2 text-sm">
                {eaResult.permission ? (
                  <p>
                    <strong>{eaResult.permission}</strong>:{" "}
                    {eaResult.allowed ? "allowed" : "denied"} ({eaResult.reason})
                  </p>
                ) : null}
                <p>Granted: {eaResult.permission_codes.join(", ") || "none"}</p>
                {eaResult.legacy_delegation_note ? (
                  <p className="text-slate-500">{eaResult.legacy_delegation_note}</p>
                ) : null}
                <ul className="list-disc space-y-1 pl-5">
                  {eaResult.grants.map((g, i) => (
                    <li key={i}>{JSON.stringify(g)}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </form>

          <div>
            <h2 className="mb-2 text-lg font-medium">Tier-2 governance queue</h2>
            {changes.length === 0 ? (
              <p className="text-sm text-slate-500">No governance changes recorded.</p>
            ) : (
              <ul className="space-y-2">
                {changes.map((c) => {
                  const isMaker = c.maker_id === currentUserId;
                  return (
                    <li key={c.id} className="rounded-md border border-slate-200 p-3 text-sm dark:border-slate-700">
                      <p>
                        <strong>{c.change_type}</strong> · {c.status}
                        {c.failure_reason ? ` · ${c.failure_reason}` : ""}
                      </p>
                      <p className="text-slate-500">
                        Reason: {c.reason}
                        {isMaker ? " · proposed by you (checker must be someone else)" : ""}
                      </p>
                      <pre className="mt-1 overflow-x-auto text-xs">
                        {JSON.stringify(c.preview ?? {}, null, 2)}
                      </pre>
                      {canManage && c.status === "pending" ? (
                        <div className="mt-2 flex flex-wrap gap-2">
                          <button
                            type="button"
                            className={smallButtonClass}
                            disabled={busy || isMaker}
                            title={isMaker ? "Maker cannot approve their own proposal" : undefined}
                            onClick={() =>
                              void act(
                                () => decideGovernanceChange(sel, c.id, "approve"),
                                "Proposal approved and applied.",
                              )
                            }
                          >
                            Approve
                          </button>
                          <button
                            type="button"
                            className={smallButtonClass}
                            disabled={busy || isMaker}
                            title={isMaker ? "Maker cannot decide their own proposal" : undefined}
                            onClick={() =>
                              void act(
                                () => decideGovernanceChange(sel, c.id, "reject"),
                                "Proposal rejected.",
                              )
                            }
                          >
                            Reject
                          </button>
                          {isMaker ? (
                            <button
                              type="button"
                              className={smallButtonClass}
                              disabled={busy}
                              onClick={() =>
                                void act(
                                  () => decideGovernanceChange(sel, c.id, "cancel"),
                                  "Proposal cancelled.",
                                )
                              }
                            >
                              Cancel own proposal
                            </button>
                          ) : null}
                        </div>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      ) : null}
    </section>
  );
}
