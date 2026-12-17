// Organisational structure client (Increment 1.2-D1). Same-origin only via
// the Next.js proxy; selectors always come from the server-verified session
// payload. Types mirror the Django serializers in
// platform_core/api/structure.py and unit_assignments.py. Permission checks
// in the UI are presentation only - the API remains the authority.
import {
  SessionRequestError,
  apiFetch,
  selectorHeaders,
  withCsrf,
} from "@/lib/auth-client";
import type { ContextSelectors } from "@/lib/auth-client";

export interface OrgUnit {
  id: string;
  code: string;
  name: string;
  unit_type: string;
  status: string;
  sensitive_boundary?: boolean;
  version?: number;
  organization_id: string;
  parent_unit_id: string | null;
}

export interface TreeNode {
  id: string;
  code: string;
  name: string;
  unit_type: string;
  status: string;
  children: TreeNode[];
}

export interface UnitType {
  code: string;
  label: string;
  can_contain: boolean;
  is_cost_bearing: boolean;
  is_location: boolean;
}

export interface UnitRelationship {
  id: string;
  from_unit_id: string;
  to_unit_id: string;
  relationship_type: string;
  valid_from: string;
  valid_to: string | null;
  note: string;
}

export interface OrgMember {
  id: string;
  membership_id?: string | null;
  email: string;
  full_name: string;
}

export interface UnitAssignment {
  id: string;
  user_id: string;
  user_email: string;
  unit_id: string;
  kind: string;
  is_primary: boolean;
  valid_from: string;
  valid_to: string | null;
  status: string;
}

export interface ReportingLine {
  id: string;
  user_id: string;
  user_email: string;
  manager_id: string;
  manager_email: string;
  unit_id: string | null;
  line_type: string;
  valid_from: string;
  valid_to: string | null;
  status: string;
}

export class StructureRequestError extends Error {
  readonly status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "StructureRequestError";
    this.status = status;
  }
}

type ErrorPayload = { error?: { message?: string } };

async function toError(response: Response): Promise<StructureRequestError> {
  const payload = (await response.json().catch(() => ({}))) as ErrorPayload;
  const message =
    payload.error?.message ??
    (response.status === 403
      ? "You do not have permission to perform this action."
      : response.status === 401
        ? "Your session has expired. Sign in again."
        : "The request could not be completed.");
  return new StructureRequestError(message, response.status);
}

async function request<T>(
  selectors: ContextSelectors | undefined,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    const withHeaders = { ...init, headers: selectorHeaders(selectors) };
    response = await apiFetch(path, init.method && init.method !== "GET" ? await withCsrf(withHeaders) : withHeaders);
  } catch (err) {
    if (err instanceof SessionRequestError) {
      throw new StructureRequestError(err.message, err.status);
    }
    throw err;
  }
  if (!response.ok) throw await toError(response);
  return (await response.json()) as T;
}

const BASE = "/api/v1/organization";

export function fetchUnitTypes(s?: ContextSelectors): Promise<UnitType[]> {
  return request(s, `${BASE}/unit-types`);
}

export function fetchUnits(s?: ContextSelectors): Promise<OrgUnit[]> {
  return request(s, `${BASE}/units`);
}

export function fetchTree(
  s?: ContextSelectors,
  atDate?: string,
): Promise<{ at: string; tree: TreeNode[] }> {
  const qs = atDate ? `?at_date=${encodeURIComponent(atDate)}` : "";
  return request(s, `${BASE}/structure/tree${qs}`);
}

export function createUnit(
  s: ContextSelectors | undefined,
  body: { code: string; name: string; unit_type: string; parent_unit_id?: string | null },
): Promise<OrgUnit> {
  return request(s, `${BASE}/units`, { method: "POST", body: JSON.stringify(body) });
}

export function updateUnit(
  s: ContextSelectors | undefined,
  unitId: string,
  body: { name?: string; status?: string },
): Promise<OrgUnit> {
  return request(s, `${BASE}/units/${unitId}`, { method: "PATCH", body: JSON.stringify(body) });
}

export function moveUnit(
  s: ContextSelectors | undefined,
  unitId: string,
  body: { parent_unit_id: string; effective_at?: string | null; reason?: string },
): Promise<OrgUnit> {
  return request(s, `${BASE}/units/${unitId}/move`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function fetchRelationships(s?: ContextSelectors): Promise<UnitRelationship[]> {
  return request(s, `${BASE}/unit-relationships`);
}

export function fetchMembers(s?: ContextSelectors): Promise<OrgMember[]> {
  return request(s, `${BASE}/members`);
}

export function fetchAssignments(s?: ContextSelectors): Promise<UnitAssignment[]> {
  return request(s, `${BASE}/unit-assignments`);
}

export function createAssignment(
  s: ContextSelectors | undefined,
  body: { user_id: string; unit_id: string; kind: string; is_primary: boolean },
): Promise<UnitAssignment> {
  return request(s, `${BASE}/unit-assignments`, { method: "POST", body: JSON.stringify(body) });
}

export function endAssignment(
  s: ContextSelectors | undefined,
  assignmentId: string,
): Promise<UnitAssignment> {
  return request(s, `${BASE}/unit-assignments/${assignmentId}/end`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function fetchReportingLines(s?: ContextSelectors): Promise<ReportingLine[]> {
  return request(s, `${BASE}/reporting-lines`);
}

export function createReportingLine(
  s: ContextSelectors | undefined,
  body: { user_id: string; manager_id: string; unit_id?: string | null; line_type: string },
): Promise<ReportingLine> {
  return request(s, `${BASE}/reporting-lines`, { method: "POST", body: JSON.stringify(body) });
}
