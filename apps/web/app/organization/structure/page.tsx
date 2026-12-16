"use client";

import { useEffect, useState } from "react";

import AppShell from "@/components/app-shell";
import RequireAuth from "@/components/require-auth";
import { useSession } from "@/components/session-provider";
import type { ContextSelectors } from "@/lib/auth-client";
import {
  StructureRequestError,
  createAssignment,
  createReportingLine,
  createUnit,
  endAssignment,
  fetchAssignments,
  fetchMembers,
  fetchRelationships,
  fetchReportingLines,
  fetchTree,
  fetchUnitTypes,
  fetchUnits,
  moveUnit,
  updateUnit,
} from "@/lib/structure";
import type {
  OrgMember,
  OrgUnit,
  ReportingLine,
  TreeNode,
  UnitAssignment,
  UnitRelationship,
  UnitType,
} from "@/lib/structure";
import { AuthorizationRequestError, proposeBoundaryChange } from "@/lib/authorization";

const inputClass =
  "mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";
const labelClass = "block text-sm font-medium";
const buttonClass =
  "rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-slate-100 dark:text-slate-900";
const smallButtonClass =
  "rounded-md border border-slate-300 px-3 py-1 text-xs font-medium disabled:opacity-50 dark:border-slate-700";

export default function StructurePage() {
  return (
    <RequireAuth>
      <AppShell>
        <StructureContent />
      </AppShell>
    </RequireAuth>
  );
}

function TreeList({ nodes, onSelect }: { nodes: TreeNode[]; onSelect: (id: string) => void }) {
  return (
    <ul className="ml-4 list-disc space-y-1">
      {nodes.map((n) => (
        <li key={n.id}>
          <button type="button" className="text-left underline-offset-2 hover:underline" onClick={() => onSelect(n.id)}>
            <span className="font-medium">{n.name}</span>{" "}
            <span className="text-xs text-slate-500">({n.code} · {n.unit_type} · {n.status})</span>
          </button>
          {n.children.length > 0 ? <TreeList nodes={n.children} onSelect={onSelect} /> : null}
        </li>
      ))}
    </ul>
  );
}

function StructureContent() {
  const { session, selectors } = useSession();
  const permissions = new Set(session?.permissions ?? []);
  const canRead = permissions.has("organization.structure.read");
  const canManage = permissions.has("organization.structure.manage");
  const canAssignRead = permissions.has("organization.unit_assignment.read");
  const canAssignManage = permissions.has("organization.unit_assignment.manage");

  const sel: ContextSelectors = {
    tenantId: selectors.tenantId ?? session?.active_tenant?.id ?? undefined,
    organizationId: selectors.organizationId ?? session?.active_organization?.id ?? undefined,
  };

  const [tree, setTree] = useState<TreeNode[]>([]);
  const [units, setUnits] = useState<OrgUnit[]>([]);
  const [types, setTypes] = useState<UnitType[]>([]);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [relationships, setRelationships] = useState<UnitRelationship[]>([]);
  const [assignments, setAssignments] = useState<UnitAssignment[]>([]);
  const [reporting, setReporting] = useState<ReportingLine[]>([]);
  const [atDate, setAtDate] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Create-unit form
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [unitType, setUnitType] = useState("department");
  const [parentId, setParentId] = useState("");
  // Selected-unit edit/move
  const [selectedId, setSelectedId] = useState("");
  const [editName, setEditName] = useState("");
  const [editStatus, setEditStatus] = useState("active");
  const [moveParentId, setMoveParentId] = useState("");
  const [moveReason, setMoveReason] = useState("");
  const [boundaryReason, setBoundaryReason] = useState("");
  // Assignment + reporting forms
  const [assignUser, setAssignUser] = useState("");
  const [assignUnit, setAssignUnit] = useState("");
  const [assignKind, setAssignKind] = useState("member");
  const [assignPrimary, setAssignPrimary] = useState(false);
  const [reportUser, setReportUser] = useState("");
  const [reportManager, setReportManager] = useState("");
  const [reportType, setReportType] = useState("solid");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!canRead) return;
    let cancelled = false;
    Promise.all([
      fetchTree(sel, atDate || undefined),
      fetchUnits(sel),
      fetchUnitTypes(sel),
      fetchMembers(sel),
      fetchRelationships(sel),
    ])
      .then(async ([treeRes, unitList, typeList, memberList, rels]) => {
        let a: UnitAssignment[] = [];
        let r: ReportingLine[] = [];
        if (canAssignRead) {
          [a, r] = await Promise.all([fetchAssignments(sel), fetchReportingLines(sel)]);
        }
        if (cancelled) return;
        setError(null);
        setTree(treeRes.tree);
        setUnits(unitList);
        setTypes(typeList);
        setMembers(memberList);
        setRelationships(rels);
        setAssignments(a);
        setReporting(r);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(
          err instanceof StructureRequestError ? err.message : "Could not load the structure.",
        );
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // sel identity changes each render; reload is driven by reloadKey/actions
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canRead, canAssignRead, atDate, sel.tenantId, sel.organizationId, reloadKey]);

  const selected = units.find((u) => u.id === selectedId) ?? null;

  function selectUnit(id: string) {
    setSelectedId(id);
    const u = units.find((x) => x.id === id);
    if (u) {
      setEditName(u.name);
      setEditStatus(u.status);
      setMoveParentId("");
    }
  }

  async function act(fn: () => Promise<unknown>, success: string) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await fn();
      setMessage(success);
      setReloadKey((key) => key + 1);
    } catch (err) {
      setError(err instanceof StructureRequestError ? err.message : "The action failed.");
    } finally {
      setBusy(false);
    }
  }

  if (!canRead) {
    return (
      <section className="space-y-3">
        <h1 className="text-2xl font-semibold">Organizational structure</h1>
        <p>Your account does not have permission to read the organizational structure.</p>
      </section>
    );
  }

  return (
    <section className="space-y-8">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold">Organizational structure</h1>
        <p className="text-sm text-slate-500">
          Structure is effective-dated: moves preserve history, and the tree can be viewed as of a
          past or future date. Reporting lines support routing only and never grant access.
        </p>
        {error ? <p role="alert" className="text-sm font-medium text-red-600">{error}</p> : null}
        {message ? <p role="status" className="text-sm font-medium text-emerald-600">{message}</p> : null}
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className={labelClass}>
          View as of date
          <input type="date" className={inputClass} value={atDate} onChange={(e) => setAtDate(e.target.value)} />
        </label>
        <button
          type="button"
          className={buttonClass}
          onClick={() => {
            setLoading(true);
            setReloadKey((key) => key + 1);
          }}
          disabled={loading}
        >
          {loading ? "Loading…" : "Reload structure"}
        </button>
      </div>

      <div>
        <h2 className="mb-2 text-lg font-medium">Structure tree</h2>
        {tree.length === 0 && !loading ? <p>No units yet.</p> : <TreeList nodes={tree} onSelect={selectUnit} />}
      </div>

      {canManage ? (
        <>
          <form
            className="space-y-3 rounded-md border border-slate-200 p-4 dark:border-slate-700"
            onSubmit={(e) => {
              e.preventDefault();
              void act(
                async () =>
                  createUnit(sel, {
                    code,
                    name,
                    unit_type: unitType,
                    parent_unit_id: parentId || null,
                  }),
                "Unit created.",
              );
            }}
          >
            <h2 className="text-lg font-medium">Create unit</h2>
            <label className={labelClass}>Code<input required className={inputClass} value={code} onChange={(e) => setCode(e.target.value)} /></label>
            <label className={labelClass}>Name<input required className={inputClass} value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label className={labelClass}>
              Type
              <select className={inputClass} value={unitType} onChange={(e) => setUnitType(e.target.value)}>
                {types.map((t) => <option key={t.code} value={t.code}>{t.label}</option>)}
              </select>
            </label>
            <label className={labelClass}>
              Parent unit
              <select className={inputClass} value={parentId} onChange={(e) => setParentId(e.target.value)}>
                <option value="">Organization root</option>
                {units.map((u) => <option key={u.id} value={u.id}>{u.name} ({u.code})</option>)}
              </select>
            </label>
            <button type="submit" className={buttonClass} disabled={busy}>Create unit</button>
          </form>

          {selected ? (
            <div className="space-y-4 rounded-md border border-slate-200 p-4 dark:border-slate-700">
              <h2 className="text-lg font-medium">
                {selected.name} <span className="text-sm text-slate-500">({selected.code})</span>
              </h2>
              <form
                className="flex flex-wrap items-end gap-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  void act(
                    async () => updateUnit(sel, selected.id, { name: editName, status: editStatus }),
                    "Unit updated.",
                  );
                }}
              >
                <label className={labelClass}>Name<input className={inputClass} value={editName} onChange={(e) => setEditName(e.target.value)} /></label>
                <label className={labelClass}>
                  Status
                  <select className={inputClass} value={editStatus} onChange={(e) => setEditStatus(e.target.value)}>
                    <option value="active">Active</option>
                    <option value="suspended">Suspended</option>
                    <option value="retired">Retired</option>
                  </select>
                </label>
                <button type="submit" className={buttonClass} disabled={busy}>Save details</button>
              </form>
              <div className="text-sm">
                <p>
                  Sensitive boundary:{" "}
                  <strong>{selected.sensitive_boundary ? "on" : "off"}</strong> (v
                  {selected.version ?? 1})
                </p>
                <form
                  className="mt-2 flex flex-wrap items-end gap-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void act(async () => {
                      try {
                        return await proposeBoundaryChange(sel, {
                          unit_id: selected.id,
                          sensitive_boundary: !selected.sensitive_boundary,
                          reason: boundaryReason,
                        });
                      } catch (err) {
                        if (err instanceof AuthorizationRequestError) {
                          throw new StructureRequestError(err.message, err.status);
                        }
                        throw err;
                      }
                    }, "Tier-2 sensitive-boundary proposal created; an independent checker must approve it in Roles & assignments.");
                  }}
                >
                  <label className={labelClass}>
                    Reason (required, Tier-2)
                    <input
                      required
                      className={inputClass}
                      value={boundaryReason}
                      onChange={(e) => setBoundaryReason(e.target.value)}
                    />
                  </label>
                  <button type="submit" className={buttonClass} disabled={busy}>
                    {selected.sensitive_boundary
                      ? "Propose removing sensitive boundary"
                      : "Propose sensitive boundary"}
                  </button>
                </form>
              </div>
              {selected.code !== "ROOT" ? (
                <form
                  className="flex flex-wrap items-end gap-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void act(
                      async () =>
                        moveUnit(sel, selected.id, {
                          parent_unit_id: moveParentId,
                          reason: moveReason,
                        }),
                      "Unit moved. History preserved.",
                    );
                  }}
                >
                  <label className={labelClass}>
                    Move under
                    <select required className={inputClass} value={moveParentId} onChange={(e) => setMoveParentId(e.target.value)}>
                      <option value="">Select parent…</option>
                      {units.filter((u) => u.id !== selected.id).map((u) => (
                        <option key={u.id} value={u.id}>{u.name} ({u.code})</option>
                      ))}
                    </select>
                  </label>
                  <label className={labelClass}>Reason (required for large moves)<input className={inputClass} value={moveReason} onChange={(e) => setMoveReason(e.target.value)} /></label>
                  <button type="submit" className={buttonClass} disabled={busy || !moveParentId}>Move unit</button>
                </form>
              ) : (
                <p className="text-sm text-slate-500">The organization root cannot be moved or retired.</p>
              )}
            </div>
          ) : (
            <p className="text-sm text-slate-500">Select a unit in the tree to edit or move it.</p>
          )}
        </>
      ) : null}

      <div>
        <h2 className="mb-2 text-lg font-medium">Non-structural relationships</h2>
        {relationships.length === 0 ? (
          <p className="text-sm text-slate-500">None recorded. These links never change containment or access.</p>
        ) : (
          <ul className="list-disc space-y-1 text-sm">
            {relationships.map((r) => (
              <li key={r.id}>
                {units.find((u) => u.id === r.from_unit_id)?.code ?? r.from_unit_id} {r.relationship_type}{" "}
                {units.find((u) => u.id === r.to_unit_id)?.code ?? r.to_unit_id}
                {r.note ? ` — ${r.note}` : ""}
              </li>
            ))}
          </ul>
        )}
      </div>

      {canAssignRead ? (
        <>
          <div>
            <h2 className="mb-2 text-lg font-medium">Unit assignments</h2>
            {assignments.length === 0 ? (
              <p className="text-sm text-slate-500">No assignments recorded.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {assignments.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center gap-2">
                    <span>
                      {a.user_email} → {units.find((u) => u.id === a.unit_id)?.name ?? a.unit_id} ({a.kind}
                      {a.is_primary ? ", primary" : ""}, from {a.valid_from.slice(0, 10)}
                      {a.valid_to ? ` to ${a.valid_to.slice(0, 10)}` : ", current"})
                    </span>
                    {canAssignManage && !a.valid_to ? (
                      <button
                        type="button"
                        className={smallButtonClass}
                        disabled={busy}
                        onClick={() => void act(async () => endAssignment(sel, a.id), "Assignment ended.")}
                      >
                        End assignment
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {canAssignManage ? (
            <>
              <form
                className="space-y-3 rounded-md border border-slate-200 p-4 dark:border-slate-700"
                onSubmit={(e) => {
                  e.preventDefault();
                  void act(
                    async () =>
                      createAssignment(sel, {
                        user_id: assignUser,
                        unit_id: assignUnit,
                        kind: assignKind,
                        is_primary: assignPrimary,
                      }),
                    "Assignment created.",
                  );
                }}
              >
                <h2 className="text-lg font-medium">Assign a member to a unit</h2>
                <label className={labelClass}>
                  Member
                  <select required className={inputClass} value={assignUser} onChange={(e) => setAssignUser(e.target.value)}>
                    <option value="">Select member…</option>
                    {members.map((m) => <option key={m.id} value={m.id}>{m.email}</option>)}
                  </select>
                </label>
                <label className={labelClass}>
                  Unit
                  <select required className={inputClass} value={assignUnit} onChange={(e) => setAssignUnit(e.target.value)}>
                    <option value="">Select unit…</option>
                    {units.map((u) => <option key={u.id} value={u.id}>{u.name} ({u.code})</option>)}
                  </select>
                </label>
                <label className={labelClass}>
                  Kind
                  <select className={inputClass} value={assignKind} onChange={(e) => setAssignKind(e.target.value)}>
                    <option value="member">Member</option>
                    <option value="manager">Manager</option>
                    <option value="deputy_manager">Deputy manager</option>
                    <option value="acting_manager">Acting manager</option>
                    <option value="functional_lead">Functional lead</option>
                    <option value="operational_lead">Operational lead</option>
                    <option value="project_member">Project member</option>
                  </select>
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={assignPrimary} onChange={(e) => setAssignPrimary(e.target.checked)} />
                  Primary assignment (member kind only)
                </label>
                <button type="submit" className={buttonClass} disabled={busy}>Create assignment</button>
              </form>

              <form
                className="space-y-3 rounded-md border border-slate-200 p-4 dark:border-slate-700"
                onSubmit={(e) => {
                  e.preventDefault();
                  void act(
                    async () =>
                      createReportingLine(sel, {
                        user_id: reportUser,
                        manager_id: reportManager,
                        line_type: reportType,
                      }),
                    "Reporting line created.",
                  );
                }}
              >
                <h2 className="text-lg font-medium">Add a reporting line</h2>
                <p className="text-sm text-slate-500">Routing and visibility only — a reporting line never grants permissions.</p>
                <label className={labelClass}>
                  Member
                  <select required className={inputClass} value={reportUser} onChange={(e) => setReportUser(e.target.value)}>
                    <option value="">Select member…</option>
                    {members.map((m) => <option key={m.id} value={m.id}>{m.email}</option>)}
                  </select>
                </label>
                <label className={labelClass}>
                  Reports to
                  <select required className={inputClass} value={reportManager} onChange={(e) => setReportManager(e.target.value)}>
                    <option value="">Select manager…</option>
                    {members.map((m) => <option key={m.id} value={m.id}>{m.email}</option>)}
                  </select>
                </label>
                <label className={labelClass}>
                  Type
                  <select className={inputClass} value={reportType} onChange={(e) => setReportType(e.target.value)}>
                    <option value="solid">Solid</option>
                    <option value="dotted">Dotted</option>
                  </select>
                </label>
                <button type="submit" className={buttonClass} disabled={busy}>Create reporting line</button>
              </form>
            </>
          ) : null}

          <div>
            <h2 className="mb-2 text-lg font-medium">Reporting lines</h2>
            {reporting.length === 0 ? (
              <p className="text-sm text-slate-500">None recorded.</p>
            ) : (
              <ul className="list-disc space-y-1 text-sm">
                {reporting.map((r) => (
                  <li key={r.id}>{r.user_email} reports to {r.manager_email} ({r.line_type})</li>
                ))}
              </ul>
            )}
          </div>
        </>
      ) : null}
    </section>
  );
}
