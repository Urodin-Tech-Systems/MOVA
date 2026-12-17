// Role administration, unit scopes, governance and effective-access client
// (Increment 1.2-D2). Same-origin only via the Next.js proxy; selectors come
// from the server-verified session. Types mirror the Django serializers in
// platform_core/api/roles.py, assignments.py and governance.py. Permission
// checks in the UI are presentation only - the API remains the authority.
import {
  SessionRequestError,
  apiFetch,
  selectorHeaders,
  withCsrf,
} from "@/lib/auth-client";
import type { ContextSelectors } from "@/lib/auth-client";

export interface PermissionCatalogEntry {
  code: string;
  module: string;
  name: string;
  description: string;
  is_sensitive: boolean;
  requires_organization: boolean;
  is_platform: boolean;
  inheritance?: string;
}

export interface RolePermissionInfo {
  code: string;
  is_sensitive: boolean;
  inheritance: string;
}

export interface OrgRole {
  id: string;
  code: string;
  name: string;
  description: string;
  status: string;
  is_system: boolean;
  version: number;
  organization_id: string | null;
  permission_codes: string[];
  permissions?: RolePermissionInfo[];
}

export interface RoleAssignmentScope {
  type: string;
  organization_id: string | null;
  unit_id: string | null;
  unit_code: string | null;
}

export interface RoleAssignmentRecord {
  id: string;
  membership_id: string;
  user_id: string;
  user_email: string;
  role_id: string;
  role_code: string;
  version: number;
  scope: RoleAssignmentScope;
  status: string;
  effective_from: string | null;
  effective_to: string | null;
  reason: string;
  source: string;
}

export interface GovernanceChangeRecord {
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

export interface EffectiveAccessGrant {
  permission_code?: string;
  code?: string;
  source_kind?: string;
  legacy_delegation?: boolean;
  [key: string]: unknown;
}

export interface EffectiveAccessResult {
  user: { id: string; email: string };
  tenant_id: string;
  organization_id: string | null;
  permission: string | null;
  allowed: boolean | null;
  reason: string | null;
  target_unit_id: string | null;
  boundary_unit_ids?: string[];
  grants: EffectiveAccessGrant[];
  permission_codes: string[];
  assignments: RoleAssignmentRecord[];
  legacy_delegation_limited?: boolean;
  legacy_delegation_note?: string;
}

export class AuthorizationRequestError extends Error {
  readonly status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = "AuthorizationRequestError";
    this.status = status;
  }
}

type ErrorPayload = { error?: { message?: string; code?: string } };

async function toError(response: Response): Promise<AuthorizationRequestError> {
  const payload = (await response.json().catch(() => ({}))) as ErrorPayload;
  const message =
    payload.error?.message ??
    (response.status === 403
      ? "You do not have permission to perform this action."
      : response.status === 409
        ? "This record was changed by someone else. Reload and try again."
        : response.status === 401
          ? "Your session has expired. Sign in again."
          : "The request could not be completed.");
  return new AuthorizationRequestError(message, response.status);
}

async function request<T>(
  selectors: ContextSelectors | undefined,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    const withHeaders = { ...init, headers: selectorHeaders(selectors) };
    response = await apiFetch(
      path,
      init.method && init.method !== "GET" ? await withCsrf(withHeaders) : withHeaders,
    );
  } catch (err) {
    if (err instanceof SessionRequestError) {
      throw new AuthorizationRequestError(err.message, err.status);
    }
    throw err;
  }
  if (!response.ok) throw await toError(response);
  return (await response.json()) as T;
}

const BASE = "/api/v1";

export function fetchPermissionCatalog(
  s?: ContextSelectors,
): Promise<PermissionCatalogEntry[]> {
  return request<{ results: PermissionCatalogEntry[] }>(s, `${BASE}/permissions`).then(
    (d) => d.results,
  );
}

export function fetchRoles(s?: ContextSelectors): Promise<OrgRole[]> {
  return request<{ results: OrgRole[] }>(s, `${BASE}/roles`).then((d) => d.results);
}

export interface CreateRoleResult extends GovernanceChangeRecord {
  governance_change_id?: string;
}

export function createRole(
  s: ContextSelectors | undefined,
  body: {
    code: string;
    name: string;
    description?: string;
    organization_id?: string | null;
    permission_codes: string[];
    reason?: string;
  },
): Promise<OrgRole | CreateRoleResult> {
  return request(s, `${BASE}/roles`, { method: "POST", body: JSON.stringify(body) });
}

export function renameRole(
  s: ContextSelectors | undefined,
  roleId: string,
  body: { name: string; description: string; expected_version: number },
): Promise<OrgRole> {
  return request(s, `${BASE}/roles/${roleId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function archiveRole(
  s: ContextSelectors | undefined,
  roleId: string,
  expectedVersion: number,
): Promise<OrgRole> {
  return request(s, `${BASE}/roles/${roleId}/archive`, {
    method: "POST",
    body: JSON.stringify({ expected_version: expectedVersion }),
  });
}

export function updateRolePermissions(
  s: ContextSelectors | undefined,
  roleId: string,
  body: { permission_codes: string[]; expected_version?: number; reason?: string },
): Promise<OrgRole | CreateRoleResult> {
  return request(s, `${BASE}/roles/${roleId}/permissions`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function fetchRoleAssignments(
  s?: ContextSelectors,
): Promise<RoleAssignmentRecord[]> {
  return request<{ results: RoleAssignmentRecord[] }>(s, `${BASE}/assignments`).then(
    (d) => d.results,
  );
}

export function createRoleAssignment(
  s: ContextSelectors | undefined,
  body: {
    membership_id: string;
    role_id: string;
    scope_type: string;
    organization_id?: string | null;
    unit_id?: string | null;
    reason?: string;
  },
): Promise<RoleAssignmentRecord | CreateRoleResult> {
  return request(s, `${BASE}/assignments`, { method: "POST", body: JSON.stringify(body) });
}

export function suspendRoleAssignment(
  s: ContextSelectors | undefined,
  assignmentId: string,
): Promise<RoleAssignmentRecord> {
  return request(s, `${BASE}/assignments/${assignmentId}/suspend`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function revokeRoleAssignment(
  s: ContextSelectors | undefined,
  assignmentId: string,
): Promise<RoleAssignmentRecord> {
  return request(s, `${BASE}/assignments/${assignmentId}/revoke`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function fetchGovernanceChanges(
  s?: ContextSelectors,
): Promise<GovernanceChangeRecord[]> {
  return request<{ results: GovernanceChangeRecord[] }>(
    s,
    `${BASE}/authorization/governance-changes`,
  ).then((d) => d.results);
}

export function proposeBoundaryChange(
  s: ContextSelectors | undefined,
  body: { unit_id: string; sensitive_boundary: boolean; reason: string },
): Promise<GovernanceChangeRecord> {
  return request(s, `${BASE}/authorization/governance-changes`, {
    method: "POST",
    body: JSON.stringify({ change_type: "sensitive_boundary", ...body }),
  });
}

export function decideGovernanceChange(
  s: ContextSelectors | undefined,
  changeId: string,
  verb: "approve" | "reject" | "cancel",
): Promise<GovernanceChangeRecord> {
  return request(s, `${BASE}/authorization/governance-changes/${changeId}/${verb}`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function fetchEffectiveAccess(
  s: ContextSelectors | undefined,
  params: { user_id: string; permission?: string; unit_id?: string },
): Promise<EffectiveAccessResult> {
  const qs = new URLSearchParams({ user_id: params.user_id });
  if (params.permission) qs.set("permission", params.permission);
  if (params.unit_id) qs.set("unit_id", params.unit_id);
  return request(s, `${BASE}/authorization/effective-access?${qs.toString()}`);
}
