// Workflow definition management client (D4.5). All calls stay same-origin
// through the authenticated Next.js proxy; backend permissions and RLS remain authoritative.
import { SessionRequestError, apiFetch, selectorHeaders, withCsrf } from "@/lib/auth-client";
import type { ContextSelectors } from "@/lib/auth-client";

export interface WorkflowVersion {
  id: string;
  definition_id: string;
  organization_id: string;
  sequence: number;
  configuration: WorkflowConfiguration;
  schema_version: number | null;
  status: "draft" | "validated" | "published" | "active" | "retired";
  version: number;
  published_at: string | null;
  activated_at: string | null;
  retired_at: string | null;
  created_at: string;
  updated_at: string;
}
export interface WorkflowDefinition {
  id: string;
  organization_id: string;
  code: string;
  domain: string;
  transaction_type: string;
  name: string;
  description: string;
  status: string;
  version: number;
  active_version: WorkflowVersion | null;
  latest_version: WorkflowVersion | null;
  created_at: string;
  updated_at: string;
}
export interface WorkflowConfiguration {
  schema_version: number;
  stages: WorkflowStage[];
}
export interface WorkflowQuorum {
  type: "any" | "all" | "count" | "percentage";
  count?: number;
  percentage?: number;
}
export interface WorkflowStage {
  id: string;
  name: string;
  approval_groups: WorkflowGroup[];
  group_quorum?: WorkflowQuorum;
  on_reject: "reject" | "return_for_correction";
  [key: string]: unknown;
}
export interface WorkflowGroup {
  id: string;
  name?: string;
  resolver: { type: string; role_code?: string; ancestor_fallback?: boolean };
  quorum: WorkflowQuorum;
  [key: string]: unknown;
}
export interface ValidationIssue { code: string; path: string; message: string }
export interface ValidationResult { valid: boolean; schema_version?: number | null; issues: ValidationIssue[] }
export interface SimulationResult {
  status: string;
  route_outcome: string;
  stages: Array<Record<string, unknown>>;
  warnings: Array<Record<string, unknown>>;
  errors: Array<Record<string, unknown>>;
  [key: string]: unknown;
}
export interface WorkflowHistory {
  version: WorkflowVersion;
  governance_changes: GovernanceRecord[];
}
export interface GovernanceRecord {
  id: string;
  change_type: string;
  target_type: string;
  target_id: string | null;
  organization_id: string | null;
  before: unknown;
  after: unknown;
  preview: unknown;
  reason: string;
  maker_id: string;
  checker_id: string | null;
  status: string;
  effective_at: string | null;
  expected_version: number | null;
  version: number;
  failure_reason: string;
  decided_at: string | null;
  applied_at: string | null;
  created_at: string | null;
}
export class WorkflowRequestError extends Error {
  readonly status?: number;
  readonly details?: unknown;
  constructor(message: string, status?: number, details?: unknown) {
    super(message); this.name = "WorkflowRequestError"; this.status = status; this.details = details;
  }
}
type ErrorPayload = { error?: { message?: string; details?: unknown } };
async function request<T>(selectors: ContextSelectors | undefined, path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    const headers = { ...selectorHeaders(selectors), ...(init.headers ?? {}) };
    const prepared = { ...init, headers };
    response = await apiFetch(path, init.method && init.method !== "GET" ? await withCsrf(prepared) : prepared);
  } catch (error) {
    if (error instanceof SessionRequestError) throw new WorkflowRequestError(error.message, error.status);
    throw error;
  }
  if (!response.ok) {
    const payload = (await response.json().catch(() => ({}))) as ErrorPayload;
    const message = payload.error?.message ?? (response.status === 403
      ? "You do not have permission to perform this action."
      : response.status === 409 ? "This record changed. Reload and try again."
      : response.status === 401 ? "Your session has expired. Sign in again."
      : "The workflow request could not be completed.");
    throw new WorkflowRequestError(message, response.status, payload.error?.details);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}
const BASE = "/api/v1";
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });
export const fetchWorkflowDefinitions = (s?: ContextSelectors) =>
  request<{results: WorkflowDefinition[]}>(s, `${BASE}/workflows`).then(x => x.results);
export const createWorkflowDefinition = (s: ContextSelectors | undefined, body: {code:string;domain:string;transaction_type:string;name:string;description:string}) =>
  request<WorkflowDefinition>(s, `${BASE}/workflows`, json("POST", body));
export const fetchWorkflowVersions = (s: ContextSelectors | undefined, id: string) =>
  request<{results: WorkflowVersion[]}>(s, `${BASE}/workflows/${id}/versions`).then(x => x.results);
export const createWorkflowVersion = (s: ContextSelectors | undefined, id: string, expected_definition_version: number) =>
  request<WorkflowVersion>(s, `${BASE}/workflows/${id}/versions`, json("POST", {expected_definition_version}));
export const updateWorkflowVersion = (s: ContextSelectors | undefined, id: string, body: {expected_version:number;configuration:WorkflowConfiguration}) =>
  request<WorkflowVersion>(s, `${BASE}/workflow-versions/${id}`, json("PATCH", body));
export const validateWorkflowVersion = (s: ContextSelectors | undefined, id: string, expected_version: number) =>
  request<WorkflowVersion & {validation:ValidationResult}>(s, `${BASE}/workflow-versions/${id}/validate`, json("POST", {expected_version}));
export const simulateWorkflowVersion = (s: ContextSelectors | undefined, id: string, body: {requester_user_id:string;as_of:string;transaction:Record<string,unknown>}) =>
  request<SimulationResult>(s, `${BASE}/workflow-versions/${id}/simulate`, json("POST", body));
export const proposeWorkflowGovernance = (s: ContextSelectors | undefined, id: string, action:"publish"|"activate", body: {expected_version:number;expected_definition_version:number;effective_at:string;reason:string;simulation:{requester_user_id:string;as_of:string;transaction:Record<string,unknown>}}) =>
  request<GovernanceRecord>(s, `${BASE}/workflow-versions/${id}/${action}`, json("POST", body));
export const retireWorkflowVersion = (s: ContextSelectors | undefined, id: string, expected_version:number, reason:string) =>
  request<WorkflowVersion>(s, `${BASE}/workflow-versions/${id}/retire`, json("POST", {expected_version,reason}));
export const withdrawWorkflowVersion = (s: ContextSelectors | undefined, id: string, expected_version:number, reason:string) =>
  request<WorkflowVersion>(s, `${BASE}/workflow-versions/${id}/withdraw`, json("POST", {expected_version,reason}));
export const fetchWorkflowHistory = (s: ContextSelectors | undefined, id: string) =>
  request<WorkflowHistory>(s, `${BASE}/workflow-versions/${id}/history`);
export interface WorkflowGovernanceFilter {
  organizationId?: string;
  changeTypes?: string[];
}
export function fetchWorkflowGovernance(
  s?: ContextSelectors,
  filter?: WorkflowGovernanceFilter,
): Promise<GovernanceRecord[]> {
  const params = new URLSearchParams();
  if (filter?.organizationId) params.set("organization_id", filter.organizationId);
  for (const changeType of filter?.changeTypes ?? []) {
    params.append("change_type", changeType);
  }
  const query = params.toString();
  return request<{ results: GovernanceRecord[] }>(
    s,
    `${BASE}/authorization/governance-changes${query ? `?${query}` : ""}`,
  ).then((x) => x.results);
}
export const decideWorkflowGovernance = (s: ContextSelectors | undefined, id:string, action:"approve"|"reject"|"cancel"|"apply", expected_version:number) =>
  request<GovernanceRecord>(s, `${BASE}/authorization/governance-changes/${id}/${action}`, json("POST", {expected_version}));
