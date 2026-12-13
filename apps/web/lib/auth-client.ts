// Browser-side authentication and session-context client (Slices A + B).
//
// All requests are same-origin: the Next.js server proxies /api/v1/* to the
// API (see next.config.ts), so the Django session cookie is first-party and
// the browser never calls or learns the upstream API URL. No tokens are
// stored by this code; the session cookie is HttpOnly and the JS-readable
// csrftoken cookie supplies the CSRF header value.
//
// Types mirror the backend serializers in
// apps/api/platform_core/api/context.py (SessionSchema) exactly.

export interface SessionUser {
  id: string;
  email: string;
  full_name: string;
}

export interface SessionTenant {
  id: string;
  name: string;
  slug: string;
  status: string;
}

export interface SessionOrganization {
  id: string;
  name: string;
  code: string;
  status: string;
}

export interface AvailableTenant {
  id: string;
  name: string;
  slug: string;
  organizations: SessionOrganization[];
  permissions: string[];
}

export interface SessionState {
  authenticated: boolean;
  csrf_token?: string;
  user?: SessionUser;
  active_tenant?: SessionTenant | null;
  active_organization?: SessionOrganization | null;
  available_tenants?: AvailableTenant[];
  permissions?: string[];
  platform_permissions?: string[];
  context_error?: string;
}

/** Server-verified context selectors; values must come from the session payload. */
export interface ContextSelectors {
  tenantId?: string | null;
  organizationId?: string | null;
}

export type SessionErrorKind =
  | "unauthenticated"
  | "forbidden"
  | "network"
  | "server"
  | "unexpected";

export class SessionRequestError extends Error {
  readonly kind: SessionErrorKind;
  readonly status?: number;

  constructor(kind: SessionErrorKind, message: string, status?: number) {
    super(message);
    this.name = "SessionRequestError";
    this.kind = kind;
    this.status = status;
  }
}

function classifyStatus(status: number): SessionErrorKind {
  if (status === 401) return "unauthenticated";
  if (status === 403) return "forbidden";
  if (status >= 500) return "server";
  return "unexpected";
}

function readCsrfCookie(): string | null {
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("csrftoken="));
  return match ? decodeURIComponent(match.slice("csrftoken=".length)) : null;
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers ?? undefined);
  headers.set("Accept", "application/json");
  if (init.body != null) {
    // JSON payloads must be labelled explicitly; otherwise the browser
    // sends string bodies as text/plain;charset=UTF-8, which DRF rejects
    // with 415. Caller headers were merged above, so this wins last.
    headers.set("Content-Type", "application/json");
  }
  try {
    return await fetch(path, {
      ...init,
      credentials: "same-origin",
      // Plain record (not a Headers instance) so mocked fetch in tests and
      // any header inspection see the same shape the callers supplied.
      headers: Object.fromEntries(headers.entries()),
    });
  } catch {
    throw new SessionRequestError("network", "Network request failed");
  }
}

export async function withCsrf(init: RequestInit = {}): Promise<RequestInit> {
  const token = readCsrfCookie();
  return {
    ...init,
    headers: {
      ...(init.headers ?? {}),
      ...(token ? { "X-CSRFToken": token } : {}),
    },
  };
}

export function selectorHeaders(selectors?: ContextSelectors): Record<string, string> {
  const headers: Record<string, string> = {};
  if (selectors?.tenantId) headers["X-Tenant-ID"] = selectors.tenantId;
  if (selectors?.organizationId) headers["X-Organization-ID"] = selectors.organizationId;
  return headers;
}

export async function fetchSession(selectors?: ContextSelectors): Promise<SessionState> {
  const response = await apiFetch("/api/v1/auth/session", {
    headers: selectorHeaders(selectors),
  });
  if (!response.ok) {
    throw new SessionRequestError(
      classifyStatus(response.status),
      "Session request failed",
      response.status,
    );
  }
  return (await response.json()) as SessionState;
}

export async function login(email: string, password: string): Promise<SessionState> {
  // Ensure the csrftoken cookie exists before any state-changing request.
  await fetchSession();
  const response = await apiFetch(
    "/api/v1/auth/login",
    await withCsrf({
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  );
  const payload = (await response.json().catch(() => ({}))) as {
    error?: { message?: string };
  };
  if (!response.ok) {
    const message = payload.error?.message ?? "Invalid email or password.";
    throw new SessionRequestError(classifyStatus(response.status), message, response.status);
  }
  // Re-bootstrap after login: the session key and CSRF token rotate at login.
  return fetchSession();
}

export async function logout(): Promise<void> {
  const response = await apiFetch("/api/v1/auth/logout", await withCsrf({ method: "POST" }));
  if (!response.ok) {
    throw new SessionRequestError(
      classifyStatus(response.status),
      "Logout failed",
      response.status,
    );
  }
}
