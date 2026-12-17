// DelegationGrant lifecycle client (Increment 1.2-D3.5, ADR-030).
// Same-origin only via the Next.js proxy; selectors come from the
// server-verified session. Types mirror the Django serializers in
// platform_core/api/delegations.py. Permission checks in the UI are
// presentation only - the API remains the authority.
import {
  SessionRequestError,
  apiFetch,
  selectorHeaders,
  withCsrf,
} from "@/lib/auth-client";
import type { ContextSelectors } from "@/lib/auth-client";

export interface DelegationScope {
  type: string;
  organization_id: string | null;
  unit_id: string | null;
  unit_code: string | null;
}

export interface DelegationGrantRecord {
  id: string;
  organization_id: string | null;
  delegator_id: string;
  delegator_email: string | null;
  recipient_id: string;
  recipient_email: string | null;
  source_assignment_id: string;
  scope: DelegationScope;
  permission_codes: string[];
  sensitive_permission_codes: string[];
  has_sensitive_permissions: boolean;
  status: string;
  lifecycle_state: string;
  acceptance_required: boolean;
  accepted_by_id: string | null;
  accepted_at: string | null;
  governance_change_id: string | null;
  governance_status: string | null;
  governance_approved_by_id: string | null;
  governance_approved_at: string | null;
  suspended_by_id: string | null;
  suspended_at: string | null;
  revoked_by_id: string | null;
  revoked_at: string | null;
  withdrawn_by_id: string | null;
  withdrawn_at: string | null;
  status_reason: string;
  effective_from: string | null;
  expires_at: string | null;
  reason: string;
  created_by_id: string | null;
  version: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface CreateDelegationGrantBody {
  recipient_membership_id: string;
  source_assignment_id: string;
  scope_type: string;
  organization_id?: string | null;
  unit_id?: string | null;
  permission_codes: string[];
  reason: string;
  effective_from?: string | null;
  expires_at: string;
}

export class DelegationRequestError extends Error {
  readonly status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = "DelegationRequestError";
    this.status = status;
  }
}

type ErrorPayload = { error?: { message?: string; code?: string } };

async function toError(response: Response): Promise<DelegationRequestError> {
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
  return new DelegationRequestError(message, response.status);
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
      throw new DelegationRequestError(err.message, err.status);
    }
    throw err;
  }
  if (!response.ok) throw await toError(response);
  return (await response.json()) as T;
}

const BASE = "/api/v1/delegation-grants";

export function fetchDelegationGrants(
  s?: ContextSelectors,
  params?: { status?: string },
): Promise<DelegationGrantRecord[]> {
  const qs = params?.status ? `?status=${encodeURIComponent(params.status)}` : "";
  return request<{ results: DelegationGrantRecord[] }>(s, `${BASE}${qs}`).then(
    (d) => d.results,
  );
}

export function fetchDelegationGrant(
  s: ContextSelectors | undefined,
  grantId: string,
): Promise<DelegationGrantRecord> {
  return request(s, `${BASE}/${grantId}`);
}

export function createDelegationGrant(
  s: ContextSelectors | undefined,
  body: CreateDelegationGrantBody,
): Promise<DelegationGrantRecord> {
  return request(s, BASE, { method: "POST", body: JSON.stringify(body) });
}

function action(
  s: ContextSelectors | undefined,
  grantId: string,
  verb: string,
  body: { reason?: string; expected_version?: number } = {},
): Promise<DelegationGrantRecord> {
  return request(s, `${BASE}/${grantId}/${verb}`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function acceptDelegationGrant(
  s: ContextSelectors | undefined,
  grantId: string,
  expectedVersion?: number,
): Promise<DelegationGrantRecord> {
  return action(s, grantId, "accept", { expected_version: expectedVersion });
}

export function withdrawDelegationGrant(
  s: ContextSelectors | undefined,
  grantId: string,
  reason = "",
): Promise<DelegationGrantRecord> {
  return action(s, grantId, "withdraw", { reason });
}

export function suspendDelegationGrant(
  s: ContextSelectors | undefined,
  grantId: string,
  reason: string,
  expectedVersion?: number,
): Promise<DelegationGrantRecord> {
  return action(s, grantId, "suspend", { reason, expected_version: expectedVersion });
}

export function reactivateDelegationGrant(
  s: ContextSelectors | undefined,
  grantId: string,
  expectedVersion?: number,
): Promise<DelegationGrantRecord> {
  return action(s, grantId, "reactivate", { expected_version: expectedVersion });
}

export function revokeDelegationGrant(
  s: ContextSelectors | undefined,
  grantId: string,
  reason: string,
  expectedVersion?: number,
): Promise<DelegationGrantRecord> {
  return action(s, grantId, "revoke", { reason, expected_version: expectedVersion });
}
