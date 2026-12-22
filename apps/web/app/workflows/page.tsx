"use client";
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import AppShell from "@/components/app-shell";
import RequireAuth from "@/components/require-auth";
import { useSession } from "@/components/session-provider";
import type { ContextSelectors } from "@/lib/auth-client";
import {
  WorkflowRequestError,
  createWorkflowDefinition,
  createWorkflowVersion,
  decideWorkflowGovernance,
  fetchWorkflowDefinitions,
  fetchWorkflowGovernance,
  fetchWorkflowHistory,
  fetchWorkflowVersions,
  proposeWorkflowGovernance,
  retireWorkflowVersion,
  simulateWorkflowVersion,
  updateWorkflowVersion,
  validateWorkflowVersion,
  withdrawWorkflowVersion,
} from "@/lib/workflow";
import type {
  GovernanceRecord,
  SimulationResult,
  ValidationResult,
  WorkflowConfiguration,
  WorkflowDefinition,
  WorkflowGroup,
  WorkflowQuorum,
  WorkflowStage,
  WorkflowVersion,
} from "@/lib/workflow";

const field =
  "mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100";
const label = "block text-sm font-medium text-slate-700 dark:text-slate-200";
const primary =
  "rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-slate-100 dark:text-slate-900";
const secondary =
  "rounded-md border border-slate-300 px-3 py-2 text-sm font-medium disabled:opacity-50 dark:border-slate-700";
const panel =
  "rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";

const blank = (): WorkflowConfiguration => ({ schema_version: 1, stages: [] });
const guardText = (v: unknown) => (v && typeof v === "object" ? JSON.stringify(v, null, 2) : "");
const parseGuard = (v: string): Record<string, unknown> | null | false => {
  if (!v.trim()) return null;
  try {
    const x: unknown = JSON.parse(v);
    return x && typeof x === "object" && !Array.isArray(x)
      ? (x as Record<string, unknown>)
      : false;
  } catch {
    return false;
  }
};
const pretty = (v: unknown) => JSON.stringify(v, null, 2);

const SINGLE_APPROVER_RESOLVERS = new Set(["requester_manager", "unit_manager"]);

function collectIdentifiers(config: WorkflowConfiguration): Set<string> {
  const ids = new Set<string>();
  for (const stage of config.stages) {
    ids.add(stage.id);
    for (const group of stage.approval_groups) ids.add(group.id);
  }
  return ids;
}

function nextIdentifier(prefix: string, existing: Set<string>, start: number): string {
  let n = Math.max(1, start);
  while (existing.has(`${prefix}_${n}`)) n += 1;
  return `${prefix}_${n}`;
}

function makeStage(config: WorkflowConfiguration): WorkflowStage {
  // Validation requires identifiers to be unique across the whole document,
  // so scan every existing stage and group instead of using array length.
  const id = nextIdentifier("stage", collectIdentifiers(config), config.stages.length + 1);
  return {
    id,
    name: `Stage ${id.slice("stage_".length)}`,
    approval_groups: [],
    on_reject: "reject",
  };
}

function makeGroup(config: WorkflowConfiguration): WorkflowGroup {
  const groupCount = config.stages.reduce((total, s) => total + s.approval_groups.length, 0);
  return {
    id: nextIdentifier("approval_group", collectIdentifiers(config), groupCount + 1),
    resolver: { type: "requester_manager" },
    quorum: { type: "any" },
  };
}

function withQuorumType(
  quorum: WorkflowQuorum | undefined,
  type: WorkflowQuorum["type"],
): WorkflowQuorum {
  if (type === "count") return { type, count: quorum?.count ?? 1 };
  if (type === "percentage") return { type, percentage: quorum?.percentage ?? 100 };
  return { type };
}

function normalizeStageQuorum(stage: WorkflowStage): WorkflowStage {
  if (stage.approval_groups.length <= 1) {
    const copy: WorkflowStage = { ...stage };
    delete copy.group_quorum;
    return copy;
  }
  const quorum = withQuorumType(
    stage.group_quorum,
    stage.group_quorum?.type ?? "any",
  );
  if (quorum.type === "count") {
    quorum.count = Math.max(1, Math.min(quorum.count ?? 1, stage.approval_groups.length));
  }
  return { ...stage, group_quorum: quorum };
}

interface DetailIssue {
  code: string;
  path: string;
  message: string;
}

function normalizeDetails(details: unknown): { issues: DetailIssue[]; raw: unknown } {
  if (details === null || details === undefined) return { issues: [], raw: null };
  if (Array.isArray(details)) {
    const issues: DetailIssue[] = [];
    for (const item of details) {
      if (typeof item === "string") {
        issues.push({ code: "validation_error", path: "", message: item });
      } else if (item && typeof item === "object") {
        const record = item as Record<string, unknown>;
        issues.push({
          code: typeof record.code === "string" ? record.code : "validation_error",
          path: typeof record.path === "string" ? record.path : "",
          message:
            typeof record.message === "string"
              ? record.message
              : typeof record.detail === "string"
                ? record.detail
                : "Invalid value.",
        });
      }
    }
    return { issues, raw: issues.length ? null : details };
  }
  if (typeof details === "object") {
    const record = details as Record<string, unknown>;
    const entries = Object.entries(record);
    const fieldErrorDictionary =
      entries.length > 0 &&
      entries.every(
        ([, value]) =>
          typeof value === "string" ||
          (Array.isArray(value) && value.every((item) => typeof item === "string")),
      );
    if (fieldErrorDictionary) {
      const issues = entries.flatMap(([path, value]) =>
        (Array.isArray(value) ? value : [value]).map((message) => ({
          code: "validation_error",
          path,
          message: String(message),
        })),
      );
      return { issues, raw: null };
    }
    return { issues: [], raw: details };
  }
  if (typeof details === "string" && details.trim()) {
    return { issues: [{ code: "validation_error", path: "", message: details }], raw: null };
  }
  return { issues: [], raw: details };
}

function Pill({ value }: { value: string }) {
  const colour = ["active", "applied", "valid"].includes(value)
    ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
    : ["pending", "approved", "validated"].includes(value)
      ? "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200"
      : ["rejected", "retired", "apply_failed", "invalid"].includes(value)
        ? "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200"
        : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200";
  return (
    <span
      className={
        "inline-flex rounded-full px-2.5 py-1 text-xs font-semibold capitalize " + colour
      }
    >
      {value.replaceAll("_", " ")}
    </span>
  );
}

function IssueList({ issues }: { issues: DetailIssue[] }) {
  return (
    <ul className="mt-2 space-y-1 text-sm text-rose-700 dark:text-rose-300">
      {issues.map((issue, index) => (
        <li key={(issue.path ?? "") + "-" + issue.code + "-" + index}>
          {issue.path ? <code>{issue.path}</code> : null}
          {issue.path ? " · " : null}
          {issue.message} <span className="text-xs">({issue.code})</span>
        </li>
      ))}
    </ul>
  );
}

export default function WorkflowsPage() {
  return (
    <RequireAuth>
      <AppShell>
        <WorkflowContent />
      </AppShell>
    </RequireAuth>
  );
}

function WorkflowContent() {
  const { session, selectors, contextEpoch, refresh } = useSession();
  const perms = useMemo(() => new Set(session?.permissions ?? []), [session?.permissions]);
  const canRead = perms.has("workflow.definition.read");
  const canManage = perms.has("workflow.definition.manage");
  const canReadQueue = perms.has("authorization.assignment.read");
  const userId = session?.user?.id ?? "";
  const sel = useMemo<ContextSelectors>(
    () => ({
      tenantId: selectors.tenantId ?? session?.active_tenant?.id ?? undefined,
      organizationId: selectors.organizationId ?? session?.active_organization?.id ?? undefined,
    }),
    [
      selectors.tenantId,
      selectors.organizationId,
      session?.active_tenant?.id,
      session?.active_organization?.id,
    ],
  );

  const [definitions, setDefinitions] = useState<WorkflowDefinition[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [versions, setVersions] = useState<WorkflowVersion[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionId, setVersionId] = useState("");
  const [config, setConfig] = useState<WorkflowConfiguration>(blank());
  const [dirty, setDirty] = useState(false);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [simulationInputUsed, setSimulationInputUsed] = useState<ReturnType<
    typeof simInput
  > | null>(null);
  const [history, setHistory] = useState<GovernanceRecord[]>([]);
  const [queue, setQueue] = useState<GovernanceRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorDetails, setErrorDetails] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [resetToken, setResetToken] = useState(0);
  const [showCreate, setShowCreate] = useState(false);
  const [create, setCreate] = useState({
    code: "",
    domain: "",
    transaction_type: "",
    name: "",
    description: "",
  });
  const [requester, setRequester] = useState(userId);
  const [amount, setAmount] = useState("");
  const [category, setCategory] = useState("");
  const [site, setSite] = useState("");
  const [reason, setReason] = useState("");
  const [safetyReason, setSafetyReason] = useState("");
  const [effective, setEffective] = useState("");
  const [badGuards, setBadGuards] = useState<string[]>([]);

  const dirtyRef = useRef(false);
  const baseVersionRef = useRef(0);
  const loadedKeyRef = useRef("");
  const loadedMetaRef = useRef<{ version: number; status: string } | null>(null);
  const appliedResetRef = useRef(0);

  const selected = definitions.find((x) => x.id === selectedId) ?? null;
  const version =
    versions.find((x) => x.id === versionId && x.definition_id === selectedId) ?? null;
  const simComplete = Boolean(
    simulation && simulation.status === "completed" && simulation.route_outcome !== "incomplete",
  );
  const parsedErrorDetails = useMemo(() => normalizeDetails(errorDetails), [errorDetails]);

  function setDirtyState(next: boolean) {
    dirtyRef.current = next;
    setDirty(next);
  }

  function setBase(next: number) {
    baseVersionRef.current = next;
  }

  function updateVersionMeta(updated: WorkflowVersion) {
    setVersions((rows) => rows.map((row) => (row.id === updated.id ? { ...row, ...updated } : row)));
  }

  const reportError = (e: unknown, fallback: string, skipDetails = false) => {
    if (e instanceof WorkflowRequestError) {
      if (e.status === 401) void refresh();
      setError(e.message || fallback);
      setErrorDetails(skipDetails ? null : (e.details ?? null));
      if (e.status === 409) setReload((x) => x + 1);
      return;
    }
    setError(fallback);
    setErrorDetails(null);
  };
  // Effects report failures through an effect event so they always call the
  // latest handler without re-running when the render closure changes.
  const onEffectError = useEffectEvent((e: unknown, fallback: string) => {
    reportError(e, fallback);
  });

  // Definitions and the organisation-scoped governance queue. The cancellation
  // flag prevents an older overlapping response from overwriting newer state.
  useEffect(() => {
    let dead = false;
    void Promise.resolve().then(async () => {
      if (dead) return;
      if (!canRead) {
        setLoading(false);
        setDefinitions([]);
        setQueue([]);
        return;
      }
      setLoading(true);
      try {
        const rows = await fetchWorkflowDefinitions(sel);
        if (dead) return;
        setDefinitions(rows);
        setSelectedId((cur) => (rows.some((x) => x.id === cur) ? cur : (rows[0]?.id ?? "")));
        if (canReadQueue && sel.organizationId) {
          const changes = await fetchWorkflowGovernance(sel, {
            organizationId: sel.organizationId,
            changeTypes: ["workflow_publish", "workflow_activate"],
          });
          if (dead) return;
          setQueue(
            changes.filter(
              (x) =>
                ["workflow_publish", "workflow_activate"].includes(x.change_type) &&
                x.organization_id === sel.organizationId,
            ),
          );
        } else {
          setQueue([]);
        }
      } catch (e) {
        if (!dead) onEffectError(e, "Could not load workflow definitions.");
      } finally {
        if (!dead) setLoading(false);
      }
    });
    return () => {
      dead = true;
    };
  }, [canRead, canReadQueue, sel, contextEpoch, reload]);

  useEffect(() => {
    let dead = false;
    void Promise.resolve().then(async () => {
      if (dead) return;
      if (!selectedId) {
        setVersions([]);
        setVersionId("");
        setVersionsLoading(false);
        return;
      }
      setVersionsLoading(true);
      try {
        const rows = await fetchWorkflowVersions(sel, selectedId);
        if (dead) return;
        setVersions(rows);
        setVersionId((cur) => (rows.some((x) => x.id === cur) ? cur : (rows[0]?.id ?? "")));
        if (rows.length === 0) setHistory([]);
      } catch (e) {
        if (dead) return;
        setVersions([]);
        setVersionId("");
        setHistory([]);
        onEffectError(e, "Could not load versions.");
      } finally {
        if (!dead) setVersionsLoading(false);
      }
    });
    return () => {
      dead = true;
    };
  }, [selectedId, sel, contextEpoch, reload]);

  // Version selection and refresh. A clean editor adopts the newest saved
  // configuration; a dirty editor keeps its local edits and its original base
  // version so a concurrent change surfaces as a 409 instead of a lost update.
  useEffect(() => {
    let dead = false;
    void Promise.resolve().then(async () => {
      if (dead) return;
      if (!versionId) {
        setHistory([]);
        return;
      }
      const selectionKey = `${contextEpoch}|${versionId}`;
      try {
        const x = await fetchWorkflowHistory(sel, versionId);
        if (dead) return;
        setHistory(x.governance_changes);
        updateVersionMeta(x.version);
        const isNewSelection = loadedKeyRef.current !== selectionKey;
        const forceReset = appliedResetRef.current !== resetToken;
        const previousMeta = loadedMetaRef.current;
        const versionChanged =
          !previousMeta ||
          previousMeta.version !== x.version.version ||
          previousMeta.status !== x.version.status;
        if (isNewSelection || forceReset || (!dirtyRef.current && versionChanged)) {
          loadedKeyRef.current = selectionKey;
          appliedResetRef.current = resetToken;
          loadedMetaRef.current = { version: x.version.version, status: x.version.status };
          setConfig(x.version.configuration ?? blank());
          setBase(x.version.version);
          setDirtyState(false);
          setValidation(null);
          setSimulation(null);
          setSimulationInputUsed(null);
          setBadGuards([]);
        }
      } catch (e) {
        if (!dead) onEffectError(e, "Could not load workflow version.");
      }
    });
    return () => {
      dead = true;
    };
  }, [versionId, sel, contextEpoch, reload, resetToken]);

  async function act<T>(fn: () => Promise<T>, ok: string): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    setErrorDetails(null);
    setNotice(null);
    try {
      const r = await fn();
      setNotice(ok);
      setReload((x) => x + 1);
      return r;
    } catch (e) {
      reportError(e, "The action could not be completed.");
      return undefined;
    } finally {
      setBusy(false);
    }
  }

  function clearVersionFeedback() {
    setError(null);
    setErrorDetails(null);
    setNotice(null);
    setReason("");
    setSafetyReason("");
  }

  function selectDefinition(id: string) {
    if (id === selectedId) return;
    setSelectedId(id);
    setVersions([]);
    setVersionId("");
    setVersionsLoading(true);
    setHistory([]);
    setConfig(blank());
    setBase(0);
    setDirtyState(false);
    setValidation(null);
    setSimulation(null);
    setSimulationInputUsed(null);
    setBadGuards([]);
    loadedKeyRef.current = "";
    loadedMetaRef.current = null;
    clearVersionFeedback();
  }

  function selectVersion(id: string) {
    if (id === versionId) return;
    setVersionId(id);
    setHistory([]);
    setConfig(blank());
    setBase(0);
    setDirtyState(false);
    setValidation(null);
    setSimulation(null);
    setSimulationInputUsed(null);
    setBadGuards([]);
    loadedKeyRef.current = "";
    loadedMetaRef.current = null;
    clearVersionFeedback();
  }

  function reloadVersion() {
    setDirtyState(false);
    setResetToken((x) => x + 1);
    setReload((x) => x + 1);
    clearVersionFeedback();
  }

  function applyConfigChange(updater: (current: WorkflowConfiguration) => WorkflowConfiguration) {
    setConfig(updater);
    setValidation(null);
    setSimulation(null);
    setSimulationInputUsed(null);
    setDirtyState(true);
  }

  function stageChange(i: number, patch: Partial<WorkflowStage>) {
    applyConfigChange((x) => ({
      ...x,
      stages: x.stages.map((s, j) => (i === j ? { ...s, ...patch } : s)),
    }));
  }

  function groupChange(i: number, j: number, patch: Partial<WorkflowGroup>) {
    applyConfigChange((x) => ({
      ...x,
      stages: x.stages.map((s, k) =>
        k !== i
          ? s
          : {
              ...s,
              approval_groups: s.approval_groups.map((g, n) => (n === j ? { ...g, ...patch } : g)),
            },
      ),
    }));
  }

  function addStage() {
    applyConfigChange((x) => ({ ...x, stages: [...x.stages, makeStage(x)] }));
  }

  function removeStage(i: number) {
    applyConfigChange((x) => ({ ...x, stages: x.stages.filter((_, j) => j !== i) }));
    // Rows after the removed index remount from the saved configuration, so
    // drop their stale guard flags while keeping earlier rows untouched.
    setBadGuards((keys) =>
      keys.filter((key) => {
        const match = /^s(\d+)(?:g(\d+))?$/.exec(key);
        return match ? Number(match[1]) < i : true;
      }),
    );
  }

  function addGroup(i: number) {
    applyConfigChange((x) => ({
      ...x,
      stages: x.stages.map((stage, index) => {
        if (index !== i) return stage;
        return normalizeStageQuorum({
          ...stage,
          approval_groups: [...stage.approval_groups, makeGroup(x)],
        });
      }),
    }));
  }

  function removeGroup(i: number, j: number) {
    applyConfigChange((x) => ({
      ...x,
      stages: x.stages.map((stage, index) =>
        index !== i
          ? stage
          : normalizeStageQuorum({
              ...stage,
              approval_groups: stage.approval_groups.filter((_, n) => n !== j),
            }),
      ),
    }));
    setBadGuards((keys) =>
      keys.filter((key) => {
        const match = /^s(\d+)(?:g(\d+))?$/.exec(key);
        if (!match) return true;
        const stageIndex = Number(match[1]);
        if (stageIndex !== i) return true;
        if (match[2] === undefined) return true;
        return Number(match[2]) < j;
      }),
    );
  }

  function changeResolver(i: number, j: number, type: string) {
    const group = config.stages[i]?.approval_groups[j];
    if (!group) return;
    const old = group.resolver;
    const resolver: WorkflowGroup["resolver"] = { type };
    if (type === "role_holder") resolver.role_code = old.role_code ?? "";
    if (type === "unit_manager") resolver.ancestor_fallback = Boolean(old.ancestor_fallback);
    let quorum = group.quorum;
    if (
      SINGLE_APPROVER_RESOLVERS.has(type) &&
      quorum.type === "count" &&
      (quorum.count ?? 1) > 1
    ) {
      quorum = { type: "count", count: 1 };
    }
    groupChange(i, j, { resolver, quorum });
  }

  function changeQuorumType(i: number, j: number, type: WorkflowQuorum["type"]) {
    const group = config.stages[i]?.approval_groups[j];
    if (!group) return;
    groupChange(i, j, { quorum: withQuorumType(group.quorum, type) });
  }

  function changeGroupQuorumType(i: number, type: WorkflowQuorum["type"]) {
    const stage = config.stages[i];
    if (!stage) return;
    stageChange(i, { group_quorum: withQuorumType(stage.group_quorum, type) });
  }

  function setGuard(i: number, j: number | null, text: string) {
    const parsed = parseGuard(text);
    const key = j === null ? `s${i}` : `s${i}g${j}`;
    setBadGuards((keys) =>
      parsed === false ? [...new Set([...keys, key])] : keys.filter((item) => item !== key),
    );
    if (parsed === false) return;
    if (j === null) {
      stageChange(i, { condition: parsed ?? undefined });
    } else {
      groupChange(i, j, { condition: parsed ?? undefined });
    }
  }

  async function createDefinition(e: React.FormEvent) {
    e.preventDefault();
    const r = await act(
      () => createWorkflowDefinition(sel, create),
      "Workflow definition created with its first draft version.",
    );
    if (r) {
      setCreate({ code: "", domain: "", transaction_type: "", name: "", description: "" });
      setShowCreate(false);
      selectDefinition(r.id);
      setNotice("Workflow definition created with its first draft version.");
    }
  }

  async function save() {
    if (!version || !canManage) return;
    if (badGuards.length) {
      setError("Correct the guard JSON fields before saving.");
      setErrorDetails(null);
      return;
    }
    setBusy(true);
    setError(null);
    setErrorDetails(null);
    setNotice(null);
    try {
      const r = await updateWorkflowVersion(sel, version.id, {
        expected_version: baseVersionRef.current,
        configuration: config,
      });
      updateVersionMeta(r);
      loadedMetaRef.current = { version: r.version, status: r.status };
      setBase(r.version);
      setDirtyState(false);
      setValidation(null);
      setSimulation(null);
      setSimulationInputUsed(null);
      setNotice("Draft saved.");
      setReload((x) => x + 1);
    } catch (e) {
      reportError(e, "Draft could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function newDraft() {
    if (!selected || !canManage) return;
    const r = await act(
      () => createWorkflowVersion(sel, selected.id, selected.version),
      "New draft created from the latest retained configuration.",
    );
    if (r) {
      loadedMetaRef.current = null;
      setVersionId(r.id);
    }
  }

  async function validate() {
    if (!version || !canManage) return;
    if (dirtyRef.current) {
      setError("Save the draft before validating.");
      setErrorDetails(null);
      return;
    }
    setBusy(true);
    setError(null);
    setErrorDetails(null);
    setNotice(null);
    try {
      const r = await validateWorkflowVersion(sel, version.id, baseVersionRef.current);
      setValidation(r.validation);
      updateVersionMeta(r);
      loadedMetaRef.current = { version: r.version, status: r.status };
      setBase(r.version);
      setNotice("Validation completed.");
      setReload((x) => x + 1);
    } catch (e) {
      if (e instanceof WorkflowRequestError && e.status === 400 && Array.isArray(e.details)) {
        const { issues } = normalizeDetails(e.details);
        if (issues.length) setValidation({ valid: false, issues });
      }
      reportError(e, "Validation could not be completed.", true);
    } finally {
      setBusy(false);
    }
  }

  function simInput() {
    const transaction: Record<string, unknown> = {};
    if (amount.trim()) transaction.amount = amount.trim();
    if (category.trim()) transaction.category = category.trim();
    if (site.trim()) transaction.site = site.trim();
    return {
      requester_user_id: requester,
      as_of: new Date().toISOString(),
      transaction,
    };
  }

  async function simulate() {
    if (!version || !canManage) return;
    if (dirtyRef.current) {
      setError("Save the draft before running a simulation.");
      setErrorDetails(null);
      return;
    }
    if (version.status === "retired") return;
    const input = simInput();
    setBusy(true);
    setError(null);
    setErrorDetails(null);
    setNotice(null);
    try {
      const r = await simulateWorkflowVersion(sel, version.id, input);
      setSimulation(r);
      setSimulationInputUsed(input);
      setNotice("Simulation completed. Review the route outcome and resolver results.");
    } catch (e) {
      reportError(e, "Simulation could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  async function propose(action: "publish" | "activate") {
    if (!selected || !version || !canManage) return;
    if (dirtyRef.current) {
      setError("Save the draft before submitting a proposal.");
      setErrorDetails(null);
      return;
    }
    if (!reason.trim() || !effective) {
      setError("A reason and effective date are required.");
      setErrorDetails(null);
      return;
    }
    if (!simulation || !simulationInputUsed || !simComplete) {
      setError("Run a complete simulation before submitting this proposal.");
      setErrorDetails(null);
      return;
    }
    const r = await act(
      () =>
        proposeWorkflowGovernance(sel, version.id, action, {
          expected_version: baseVersionRef.current,
          expected_definition_version: selected.version,
          effective_at: new Date(effective).toISOString(),
          reason: reason.trim(),
          simulation: simulationInputUsed,
        }),
      action === "publish"
        ? "Publication proposal submitted for independent review."
        : "Activation proposal submitted for independent review.",
    );
    if (r) setReason("");
  }

  async function safetyAction() {
    if (!version || !canManage || !safetyReason.trim()) return;
    const trimmed = safetyReason.trim();
    const active = version.status === "active";
    const r = await act(
      () =>
        active
          ? withdrawWorkflowVersion(sel, version.id, version.version, trimmed)
          : retireWorkflowVersion(sel, version.id, version.version, trimmed),
      active ? "Active version withdrawn." : "Workflow version retired.",
    );
    if (r) setSafetyReason("");
  }

  async function queueAction(
    item: GovernanceRecord,
    action: "approve" | "reject" | "cancel" | "apply",
  ) {
    const messages = {
      approve: "Proposal approved.",
      reject: "Proposal rejected.",
      cancel: "Proposal cancelled.",
      apply: "Approved workflow change applied.",
    };
    await act(
      () => decideWorkflowGovernance(sel, item.id, action, item.version),
      messages[action],
    );
  }

  if (!canRead) {
    return (
      <section className={panel}>
        <h1 className="text-xl font-semibold">Workflow definitions</h1>
        <p role="alert" className="mt-2 text-sm">
          Your account does not have permission to read workflow definitions in this organisation.
        </p>
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-slate-500">
            Platform core / configuration
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">Workflow definitions</h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-600 dark:text-slate-300">
            Configure versioned approval routes for this organisation. Validate and simulate a draft
            before submitting publication or activation for independent approval.
          </p>
        </div>
        {canManage ? (
          <button
            type="button"
            className={primary}
            onClick={() => setShowCreate((x) => !x)}
          >
            {showCreate ? "Close" : "New definition"}
          </button>
        ) : null}
      </header>
      {error ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-200"
        >
          <p>{error}</p>
          {parsedErrorDetails.issues.length ? (
            <IssueList issues={parsedErrorDetails.issues} />
          ) : parsedErrorDetails.raw ? (
            <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-white/60 p-2 text-xs dark:bg-slate-950/60">
              {pretty(parsedErrorDetails.raw)}
            </pre>
          ) : null}
        </div>
      ) : null}
      {notice ? (
        <p
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
        >
          {notice}
        </p>
      ) : null}
      {showCreate && canManage ? (
        <form onSubmit={createDefinition} className={panel + " grid gap-3 sm:grid-cols-2"}>
          <div className="sm:col-span-2">
            <h2 className="font-semibold">Create workflow definition</h2>
            <p className="text-xs text-slate-500">
              Code, domain and transaction type are stable identifiers for future integrations.
            </p>
          </div>
          {(["code", "domain", "transaction_type", "name"] as const).map((k) => (
            <label className={label} key={k}>
              {k.replaceAll("_", " ")}
              <input
                required
                maxLength={k === "name" ? 255 : 64}
                className={field}
                value={create[k]}
                onChange={(e) => setCreate((x) => ({ ...x, [k]: e.target.value }))}
              />
            </label>
          ))}
          <label className={label + " sm:col-span-2"}>
            Description
            <textarea
              className={field}
              rows={2}
              value={create.description}
              onChange={(e) => setCreate((x) => ({ ...x, description: e.target.value }))}
            />
          </label>
          <div className="sm:col-span-2">
            <button className={primary} disabled={busy}>
              Create definition
            </button>
          </div>
        </form>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-[minmax(240px,0.75fr)_minmax(0,2fr)]">
        <aside className={panel + " space-y-3"}>
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">Definitions</h2>
            <span className="text-xs text-slate-500">{definitions.length} total</span>
          </div>
          {loading ? (
            <p role="status" className="text-sm text-slate-500">
              Loading definitions…
            </p>
          ) : definitions.length === 0 ? (
            <p className="text-sm text-slate-500">
              No workflow definitions exist in this organisation.
            </p>
          ) : (
            <ul className="space-y-2">
              {definitions.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    aria-pressed={selectedId === d.id}
                    onClick={() => selectDefinition(d.id)}
                    className={
                      "w-full rounded-lg border p-3 text-left " +
                      (selectedId === d.id
                        ? "border-slate-900 bg-slate-50 dark:border-slate-300 dark:bg-slate-800"
                        : "border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800")
                    }
                  >
                    <span className="block text-sm font-semibold">{d.name}</span>
                    <span className="mt-1 block text-xs text-slate-500">
                      {d.code} · {d.domain} / {d.transaction_type}
                    </span>
                    <span className="mt-2 flex items-center gap-2 text-xs text-slate-500">
                      <Pill value={d.active_version ? "active" : d.status} />
                      {d.active_version ? "v" + d.active_version.sequence + " active" : "No active version"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>
        <div className="min-w-0 space-y-5">
          {selected ? (
            <>
              <section className={panel}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="text-lg font-semibold">{selected.name}</h2>
                    <p className="mt-1 text-sm text-slate-500">
                      {selected.code} · {selected.domain} · {selected.transaction_type}
                    </p>
                    <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                      {selected.description || "No description provided."}
                    </p>
                  </div>
                  <div className="text-right text-xs text-slate-500">
                    Definition version {selected.version}
                    <br />
                    {selected.active_version
                      ? "Active: v" + selected.active_version.sequence
                      : "No active version"}
                  </div>
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <label htmlFor="workflow-version" className="text-xs font-medium text-slate-500">
                    Version
                  </label>
                  <select
                    id="workflow-version"
                    className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
                    value={versionId}
                    onChange={(e) => selectVersion(e.target.value)}
                  >
                    {versions.map((v) => (
                      <option key={v.id} value={v.id}>
                        v{v.sequence} · {v.status}
                      </option>
                    ))}
                  </select>
                  {canManage && !versions.some((v) => ["draft", "validated"].includes(v.status)) ? (
                    <button
                      className={secondary}
                      type="button"
                      disabled={busy}
                      onClick={() => void newDraft()}
                    >
                      Create next draft
                    </button>
                  ) : null}
                </div>
              </section>
              {versionsLoading ? (
                <section className={panel}>
                  <p role="status" className="text-sm text-slate-500">
                    Loading versions…
                  </p>
                </section>
              ) : version ? (
                <>
                  <section className={panel}>
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <h2 className="font-semibold">Version {version.sequence}</h2>
                          <Pill value={version.status} />
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          Record version {version.version} · Schema{" "}
                          {version.schema_version ?? "not validated"}
                        </p>
                        {dirty ? (
                          <p
                            role="status"
                            className="mt-1 text-xs font-medium text-amber-700 dark:text-amber-300"
                          >
                            Unsaved changes — save the draft before validating or simulating.
                          </p>
                        ) : null}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          className={secondary}
                          type="button"
                          disabled={busy}
                          onClick={reloadVersion}
                        >
                          Reload version
                        </button>
                        {canManage && ["draft", "validated"].includes(version.status) ? (
                          <>
                            <button
                              className={secondary}
                              type="button"
                              disabled={busy || badGuards.length > 0}
                              onClick={() => void save()}
                            >
                              Save draft
                            </button>
                            <button
                              className={primary}
                              type="button"
                              disabled={busy || dirty || badGuards.length > 0}
                              onClick={() => void validate()}
                            >
                              Validate
                            </button>
                          </>
                        ) : null}
                      </div>
                    </div>
                    {["draft", "validated"].includes(version.status) ? (
                      <div className="mt-5 space-y-4">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h3 className="font-medium">Approval route editor</h3>
                          {canManage ? (
                            <button
                              className={secondary}
                              type="button"
                              disabled={busy || config.stages.length >= 50}
                              onClick={addStage}
                            >
                              Add stage
                            </button>
                          ) : null}
                        </div>
                        <p className="text-xs text-slate-500">
                          Stages run in sequence. Each can contain approval groups. Guards use typed
                          declarative JSON, not executable expressions. Unsupported authority and
                          budget resolvers are not available.
                        </p>
                        {config.stages.length === 0 ? (
                          <p className="rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-500 dark:border-slate-700">
                            No stages yet. Add a stage to configure the route.
                          </p>
                        ) : (
                          config.stages.map((s, i) => (
                            <article
                              key={s.id + "-" + i}
                              className="rounded-lg border border-slate-200 p-4 dark:border-slate-700"
                            >
                              <div className="flex items-center justify-between">
                                <h4 className="font-semibold">Stage {i + 1}</h4>
                                <button
                                  type="button"
                                  className="text-xs text-rose-700 underline dark:text-rose-300"
                                  disabled={!canManage || busy}
                                  onClick={() => removeStage(i)}
                                >
                                  Remove stage
                                </button>
                              </div>
                              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                                <label className={label}>
                                  Stage ID
                                  <input
                                    className={field}
                                    value={s.id}
                                    disabled={!canManage || busy}
                                    onChange={(e) => stageChange(i, { id: e.target.value })}
                                  />
                                </label>
                                <label className={label}>
                                  Stage name
                                  <input
                                    className={field}
                                    value={s.name}
                                    disabled={!canManage || busy}
                                    onChange={(e) => stageChange(i, { name: e.target.value })}
                                  />
                                </label>
                                <label className={label}>
                                  On rejection
                                  <select
                                    className={field}
                                    value={s.on_reject}
                                    disabled={!canManage || busy}
                                    onChange={(e) =>
                                      stageChange(i, {
                                        on_reject: e.target.value as WorkflowStage["on_reject"],
                                      })
                                    }
                                  >
                                    <option value="reject">Reject transaction</option>
                                    <option value="return_for_correction">
                                      Return for correction
                                    </option>
                                  </select>
                                </label>
                                <label className={label}>
                                  Stage guard (JSON)
                                  <textarea
                                    className={field}
                                    rows={3}
                                    spellCheck={false}
                                    defaultValue={guardText(s.condition)}
                                    disabled={!canManage || busy}
                                    placeholder='{"operand":"transaction.amount","operator":"gte","value":100}'
                                    onBlur={(e) => setGuard(i, null, e.target.value)}
                                  />
                                  {badGuards.includes("s" + i) ? (
                                    <span role="alert" className="text-xs text-rose-600">
                                      Enter a valid JSON object.
                                    </span>
                                  ) : (
                                    <span className="text-xs font-normal text-slate-500">
                                      Optional typed condition.
                                    </span>
                                  )}
                                </label>
                              </div>
                              <div className="mt-4 space-y-3 border-t border-slate-200 pt-4 dark:border-slate-700">
                                <div className="flex items-center justify-between">
                                  <h5 className="text-sm font-semibold">Approval groups</h5>
                                  <button
                                    type="button"
                                    className={secondary}
                                    disabled={
                                      !canManage || busy || s.approval_groups.length >= 20
                                    }
                                    onClick={() => addGroup(i)}
                                  >
                                    Add group
                                  </button>
                                </div>
                                {s.approval_groups.map((g, j) => (
                                  <div
                                    key={g.id + "-" + j}
                                    className="rounded-md bg-slate-50 p-3 dark:bg-slate-950"
                                  >
                                    <div className="mb-3 flex justify-between">
                                      <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                        Group {j + 1}
                                      </span>
                                      <button
                                        type="button"
                                        className="text-xs text-rose-700 underline dark:text-rose-300"
                                        disabled={!canManage || busy}
                                        onClick={() => removeGroup(i, j)}
                                      >
                                        Remove
                                      </button>
                                    </div>
                                    <div className="grid gap-3 sm:grid-cols-2">
                                      <label className={label}>
                                        Group ID
                                        <input
                                          className={field}
                                          value={g.id}
                                          disabled={!canManage || busy}
                                          onChange={(e) =>
                                            groupChange(i, j, { id: e.target.value })
                                          }
                                        />
                                      </label>
                                      <label className={label}>
                                        Group name
                                        <input
                                          className={field}
                                          value={g.name ?? ""}
                                          disabled={!canManage || busy}
                                          onChange={(e) =>
                                            groupChange(i, j, { name: e.target.value })
                                          }
                                        />
                                      </label>
                                      <label className={label}>
                                        Approver resolver
                                        <select
                                          className={field}
                                          value={g.resolver.type}
                                          disabled={!canManage || busy}
                                          onChange={(e) =>
                                            changeResolver(i, j, e.target.value)
                                          }
                                        >
                                          <option value="requester_manager">
                                            Requester manager
                                          </option>
                                          <option value="unit_manager">Unit manager</option>
                                          <option value="role_holder">Role holder</option>
                                          <option value="functional_lead">Functional lead</option>
                                        </select>
                                      </label>
                                      {g.resolver.type === "role_holder" ? (
                                        <label className={label}>
                                          Role code
                                          <input
                                            className={field}
                                            value={g.resolver.role_code ?? ""}
                                            disabled={!canManage || busy}
                                            onChange={(e) =>
                                              groupChange(i, j, {
                                                resolver: {
                                                  ...g.resolver,
                                                  role_code: e.target.value,
                                                },
                                              })
                                            }
                                          />
                                        </label>
                                      ) : null}
                                      {g.resolver.type === "unit_manager" ? (
                                        <label className="flex items-center gap-2 text-sm">
                                          <input
                                            type="checkbox"
                                            checked={Boolean(g.resolver.ancestor_fallback)}
                                            disabled={!canManage || busy}
                                            onChange={(e) =>
                                              groupChange(i, j, {
                                                resolver: {
                                                  ...g.resolver,
                                                  ancestor_fallback: e.target.checked,
                                                },
                                              })
                                            }
                                          />
                                          Allow ancestor fallback
                                        </label>
                                      ) : null}
                                      <label className={label}>
                                        Quorum
                                        <select
                                          className={field}
                                          value={g.quorum.type}
                                          disabled={!canManage || busy}
                                          onChange={(e) =>
                                            changeQuorumType(
                                              i,
                                              j,
                                              e.target.value as WorkflowQuorum["type"],
                                            )
                                          }
                                        >
                                          <option value="any">Any approver</option>
                                          <option value="all">All approvers</option>
                                          <option value="count">Fixed count</option>
                                          <option value="percentage">Percentage</option>
                                        </select>
                                      </label>
                                      {g.quorum.type === "count" ? (
                                        <label className={label}>
                                          Required approvals
                                          <input
                                            type="number"
                                            min={1}
                                            max={
                                              SINGLE_APPROVER_RESOLVERS.has(g.resolver.type)
                                                ? 1
                                                : 100
                                            }
                                            className={field}
                                            value={g.quorum.count ?? 1}
                                            disabled={!canManage || busy}
                                            onChange={(e) =>
                                              groupChange(i, j, {
                                                quorum: {
                                                  ...g.quorum,
                                                  count: Number(e.target.value),
                                                },
                                              })
                                            }
                                          />
                                        </label>
                                      ) : null}
                                      {g.quorum.type === "percentage" ? (
                                        <label className={label}>
                                          Required percentage
                                          <input
                                            type="number"
                                            min={1}
                                            max={100}
                                            className={field}
                                            value={g.quorum.percentage ?? 100}
                                            disabled={!canManage || busy}
                                            onChange={(e) =>
                                              groupChange(i, j, {
                                                quorum: {
                                                  ...g.quorum,
                                                  percentage: Number(e.target.value),
                                                },
                                              })
                                            }
                                          />
                                        </label>
                                      ) : null}
                                      <label className={label + " sm:col-span-2"}>
                                        Group guard (JSON)
                                        <textarea
                                          className={field}
                                          rows={2}
                                          spellCheck={false}
                                          defaultValue={guardText(g.condition)}
                                          disabled={!canManage || busy}
                                          placeholder='{"operand":"transaction.category","operator":"eq","value":"PURCHASE"}'
                                          onBlur={(e) => setGuard(i, j, e.target.value)}
                                        />
                                        {badGuards.includes("s" + i + "g" + j) ? (
                                          <span role="alert" className="text-xs text-rose-600">
                                            Enter a valid JSON object.
                                          </span>
                                        ) : null}
                                      </label>
                                    </div>
                                  </div>
                                ))}
                                {s.approval_groups.length === 0 ? (
                                  <p className="text-xs text-slate-500">
                                    Add at least one approval group.
                                  </p>
                                ) : null}
                                {s.approval_groups.length > 1 ? (
                                  <div className="rounded-md border border-slate-200 p-3 dark:border-slate-700">
                                    <p className="text-sm font-semibold">
                                      Stage quorum across approval groups
                                    </p>
                                    <p className="text-xs text-slate-500">
                                      Required when a stage has more than one approval group.
                                    </p>
                                    <div className="mt-2 grid gap-3 sm:grid-cols-2">
                                      <label className={label}>
                                        Group quorum
                                        <select
                                          className={field}
                                          value={s.group_quorum?.type ?? "any"}
                                          disabled={!canManage || busy}
                                          onChange={(e) =>
                                            changeGroupQuorumType(
                                              i,
                                              e.target.value as WorkflowQuorum["type"],
                                            )
                                          }
                                        >
                                          <option value="any">Any approval group</option>
                                          <option value="all">All approval groups</option>
                                          <option value="count">Fixed count</option>
                                          <option value="percentage">Percentage</option>
                                        </select>
                                      </label>
                                      {s.group_quorum?.type === "count" ? (
                                        <label className={label}>
                                          Required groups
                                          <input
                                            type="number"
                                            min={1}
                                            max={s.approval_groups.length}
                                            className={field}
                                            value={s.group_quorum.count ?? 1}
                                            disabled={!canManage || busy}
                                            onChange={(e) =>
                                              stageChange(i, {
                                                group_quorum: {
                                                  ...s.group_quorum,
                                                  type: "count",
                                                  count: Number(e.target.value),
                                                },
                                              })
                                            }
                                          />
                                        </label>
                                      ) : null}
                                      {s.group_quorum?.type === "percentage" ? (
                                        <label className={label}>
                                          Required group percentage
                                          <input
                                            type="number"
                                            min={1}
                                            max={100}
                                            className={field}
                                            value={s.group_quorum.percentage ?? 100}
                                            disabled={!canManage || busy}
                                            onChange={(e) =>
                                              stageChange(i, {
                                                group_quorum: {
                                                  ...s.group_quorum,
                                                  type: "percentage",
                                                  percentage: Number(e.target.value),
                                                },
                                              })
                                            }
                                          />
                                        </label>
                                      ) : null}
                                    </div>
                                  </div>
                                ) : null}
                              </div>
                            </article>
                          ))
                        )}
                        {canManage ? (
                          <div className="flex justify-end">
                            <button
                              type="button"
                              className={primary}
                              disabled={busy || badGuards.length > 0}
                              onClick={() => void save()}
                            >
                              Save draft
                            </button>
                          </div>
                        ) : null}
                      </div>
                    ) : (
                      <p className="mt-4 text-sm text-slate-500">
                        This version is immutable. Create a new draft to make changes.
                      </p>
                    )}
                    {validation ? (
                      <div className="mt-4 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
                        <div className="flex items-center gap-2">
                          <Pill value={validation.valid ? "valid" : "invalid"} />
                          <span className="text-sm font-medium">Validation result</span>
                        </div>
                        {validation.issues.length ? (
                          <IssueList issues={validation.issues} />
                        ) : (
                          <p className="mt-2 text-sm text-emerald-700 dark:text-emerald-300">
                            Configuration passed validation.
                          </p>
                        )}
                      </div>
                    ) : null}
                  </section>
                  {canManage && version.status !== "retired" ? (
                    <section className={panel}>
                      <h2 className="font-semibold">Simulation</h2>
                      <p className="mt-1 text-xs text-slate-500">
                        Uses synthetic transaction attributes and the selected requester. Simulation
                        is read-only and does not create tasks or approvals.
                      </p>
                      <div className="mt-4 grid gap-3 sm:grid-cols-2">
                        <label className={label}>
                          Requester user ID
                          <input
                            className={field}
                            value={requester}
                            disabled={busy}
                            onChange={(e) => {
                              setRequester(e.target.value);
                              setSimulation(null);
                              setSimulationInputUsed(null);
                            }}
                            placeholder="User UUID"
                          />
                        </label>
                        <label className={label}>
                          Transaction amount
                          <input
                            className={field}
                            inputMode="decimal"
                            value={amount}
                            disabled={busy}
                            onChange={(e) => {
                              setAmount(e.target.value);
                              setSimulation(null);
                              setSimulationInputUsed(null);
                            }}
                            placeholder="e.g. 125000.00"
                          />
                        </label>
                        <label className={label}>
                          Transaction category
                          <input
                            className={field}
                            value={category}
                            disabled={busy}
                            onChange={(e) => {
                              setCategory(e.target.value);
                              setSimulation(null);
                              setSimulationInputUsed(null);
                            }}
                            placeholder="e.g. PURCHASE"
                          />
                        </label>
                        <label className={label}>
                          Site code
                          <input
                            className={field}
                            value={site}
                            disabled={busy}
                            onChange={(e) => {
                              setSite(e.target.value);
                              setSimulation(null);
                              setSimulationInputUsed(null);
                            }}
                            placeholder="e.g. SITE_MAIN"
                          />
                        </label>
                      </div>
                      <button
                        type="button"
                        className={primary + " mt-4"}
                        disabled={busy || dirty}
                        onClick={() => void simulate()}
                      >
                        Run simulation
                      </button>
                      {dirty ? (
                        <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">
                          Save the draft before running a simulation.
                        </p>
                      ) : null}
                      {simulation ? (
                        <div className="mt-4 space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
                          <div className="flex gap-2">
                            <Pill value={simulation.status} />
                            <Pill value={simulation.route_outcome} />
                          </div>
                          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-3 text-xs dark:bg-slate-950">
                            {pretty(simulation)}
                          </pre>
                        </div>
                      ) : null}
                    </section>
                  ) : null}
                  {canManage && (version.status === "validated" || version.status === "published") ? (
                    <section className={panel}>
                      <h2 className="font-semibold">Governance submission</h2>
                      <p className="mt-1 text-xs text-slate-500">
                        Requires a complete simulation, reason, effective date and independent
                        checker. Future-effective approvals are not applied automatically.
                      </p>
                      <div className="mt-4 grid gap-3 sm:grid-cols-2">
                        <label className={label + " sm:col-span-2"}>
                          Reason
                          <textarea
                            className={field}
                            rows={2}
                            value={reason}
                            disabled={busy}
                            onChange={(e) => setReason(e.target.value)}
                            placeholder="Explain why this version should be published or activated."
                          />
                        </label>
                        <label className={label}>
                          Effective date and time
                          <input
                            type="datetime-local"
                            className={field}
                            value={effective}
                            disabled={busy}
                            onChange={(e) => setEffective(e.target.value)}
                          />
                        </label>
                      </div>
                      <div className="mt-3">
                        {version.status === "validated" ? (
                          <button
                            className={primary}
                            type="button"
                            disabled={
                              busy ||
                              dirty ||
                              !simComplete ||
                              !reason.trim() ||
                              !effective
                            }
                            onClick={() => void propose("publish")}
                          >
                            Submit publication proposal
                          </button>
                        ) : (
                          <button
                            className={primary}
                            type="button"
                            disabled={
                              busy ||
                              dirty ||
                              !simComplete ||
                              !reason.trim() ||
                              !effective
                            }
                            onClick={() => void propose("activate")}
                          >
                            Submit activation proposal
                          </button>
                        )}
                      </div>
                      {!simulation ? (
                        <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">
                          Run a complete simulation before submitting.
                        </p>
                      ) : !simComplete ? (
                        <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">
                          The simulation route is incomplete. Run a complete simulation before
                          submitting.
                        </p>
                      ) : null}
                    </section>
                  ) : null}
                  {canManage && ["draft", "validated", "active"].includes(version.status) ? (
                    <section className={panel}>
                      <h2 className="font-semibold">Safety actions</h2>
                      <p className="mt-1 text-xs text-slate-500">
                        Immediate and audited. Retired versions are terminal; restoration creates a
                        new draft.
                      </p>
                      <label className={label + " mt-3 block"}>
                        Reason
                        <input
                          className={field}
                          value={safetyReason}
                          disabled={busy}
                          onChange={(e) => setSafetyReason(e.target.value)}
                          placeholder="Reason for retirement or withdrawal"
                        />
                      </label>
                      <div className="mt-3">
                        {version.status === "active" ? (
                          <button
                            type="button"
                            className={secondary}
                            disabled={busy || !safetyReason.trim()}
                            onClick={() => void safetyAction()}
                          >
                            Withdraw active version
                          </button>
                        ) : (
                          <button
                            type="button"
                            className={secondary}
                            disabled={busy || !safetyReason.trim()}
                            onClick={() => void safetyAction()}
                          >
                            {version.status === "draft" ? "Retire draft" : "Retire version"}
                          </button>
                        )}
                      </div>
                    </section>
                  ) : null}
                  <section className={panel}>
                    <h2 className="font-semibold">Version history</h2>
                    {history.length === 0 ? (
                      <p className="mt-2 text-sm text-slate-500">
                        No governance history recorded for this version.
                      </p>
                    ) : (
                      <ul className="mt-3 space-y-3">
                        {history.map((x) => (
                          <li
                            key={x.id}
                            className="border-l-2 border-slate-300 pl-3 dark:border-slate-700"
                          >
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-sm font-medium">
                                {x.change_type.replaceAll("_", " ")}
                              </span>
                              <Pill value={x.status} />
                            </div>
                            <p className="mt-1 text-sm">{x.reason}</p>
                            <p className="mt-1 text-xs text-slate-500">
                              Effective{" "}
                              {x.effective_at
                                ? new Date(x.effective_at).toLocaleString()
                                : "immediately"}{" "}
                              ·{" "}
                              {x.created_at
                                ? new Date(x.created_at).toLocaleString()
                                : "date unavailable"}
                            </p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                </>
              ) : (
                <section className={panel}>No version is available.</section>
              )}
            </>
          ) : (
            <section className={panel}>
              <h2 className="font-semibold">Select a workflow definition</h2>
              <p className="mt-1 text-sm text-slate-500">
                Choose a definition or create one to begin.
              </p>
            </section>
          )}
        </div>
      </div>
      {canReadQueue ? (
        <section className={panel + " space-y-3"}>
          <div className="flex flex-wrap items-center justify-between">
            <div>
              <h2 className="font-semibold">Workflow governance queue</h2>
              <p className="mt-1 text-xs text-slate-500">
                Publication and activation proposals for the active organisation.
              </p>
            </div>
            <span className="text-xs text-slate-500">
              {queue.filter((x) => x.status === "pending").length} pending
            </span>
          </div>
          {!canManage && queue.length > 0 ? (
            <p className="text-xs text-slate-500">
              Approving, rejecting and applying workflow proposals requires workflow definition
              management permission.
            </p>
          ) : null}
          {!sel.organizationId ? (
            <p className="text-sm text-slate-500">
              Select an organisation to view workflow governance proposals.
            </p>
          ) : queue.length === 0 ? (
            <p className="text-sm text-slate-500">No workflow governance proposals are recorded.</p>
          ) : (
            queue.map((item) => (
              <article
                key={item.id}
                className="rounded-lg border border-slate-200 p-3 dark:border-slate-700"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-semibold">
                      {item.change_type.replaceAll("_", " ")} · {item.target_type}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Effective{" "}
                      {item.effective_at
                        ? new Date(item.effective_at).toLocaleString()
                        : "immediately"}
                    </p>
                  </div>
                  <Pill value={item.status} />
                </div>
                <p className="mt-2 text-sm">{item.reason}</p>
                <details className="mt-2">
                  <summary className="cursor-pointer text-xs font-medium">
                    Review impact preview
                  </summary>
                  <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-3 text-xs dark:bg-slate-950">
                    {pretty(item.after ?? item.preview)}
                  </pre>
                </details>
                <div className="mt-3 flex flex-wrap gap-2">
                  {item.status === "pending" && item.maker_id === userId ? (
                    <button
                      className={secondary}
                      type="button"
                      disabled={busy}
                      onClick={() => void queueAction(item, "cancel")}
                    >
                      Cancel proposal
                    </button>
                  ) : null}
                  {item.status === "pending" && item.maker_id !== userId && canManage ? (
                    <>
                      <button
                        className={primary}
                        type="button"
                        disabled={busy}
                        onClick={() => void queueAction(item, "approve")}
                      >
                        Approve
                      </button>
                      <button
                        className={secondary}
                        type="button"
                        disabled={busy}
                        onClick={() => void queueAction(item, "reject")}
                      >
                        Reject
                      </button>
                    </>
                  ) : null}
                  {item.status === "approved" && canManage ? (
                    <button
                      className={primary}
                      type="button"
                      disabled={busy}
                      onClick={() => void queueAction(item, "apply")}
                    >
                      Apply approved change
                    </button>
                  ) : null}
                </div>
              </article>
            ))
          )}
        </section>
      ) : null}
    </div>
  );
}
