// Browser-side authentication client (Slice A).
//
// All requests are same-origin: the Next.js server proxies /api/v1/* to the
// API (see next.config.ts), so the Django session cookie is first-party.
// No tokens are stored by this code; the session cookie is HttpOnly and the
// JS-readable csrftoken cookie supplies the CSRF header value.

export interface SessionUser {
  id: string;
  email: string;
  full_name: string;
}

export interface SessionState {
  authenticated: boolean;
  csrf_token?: string;
  user?: SessionUser;
  active_tenant?: { id: string; name: string; slug: string } | null;
  active_organization?: { id: string; name: string; code: string } | null;
}

function readCsrfCookie(): string | null {
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("csrftoken="));
  return match ? decodeURIComponent(match.slice("csrftoken=".length)) : null;
}

async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  return fetch(path, {
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
    ...init,
  });
}

async function withCsrf(init: RequestInit = {}): Promise<RequestInit> {
  const token = readCsrfCookie();
  return {
    ...init,
    headers: {
      ...(init.headers ?? {}),
      ...(token ? { "X-CSRFToken": token } : {}),
    },
  };
}

export async function fetchSession(): Promise<SessionState> {
  const response = await apiFetch("/api/v1/auth/session");
  if (!response.ok) {
    throw new Error("Session request failed");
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
    user?: SessionUser;
    error?: { message?: string };
  };
  if (!response.ok) {
    throw new Error(payload.error?.message ?? "Invalid email or password.");
  }
  // Re-bootstrap after login: the session key and CSRF token rotate at login.
  return fetchSession();
}

export async function logout(): Promise<void> {
  const response = await apiFetch("/api/v1/auth/logout", await withCsrf({ method: "POST" }));
  if (!response.ok) {
    throw new Error("Logout failed");
  }
}
