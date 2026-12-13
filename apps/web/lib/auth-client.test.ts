import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { login, logout } from "./auth-client";

type FetchCall = { url: string; init: RequestInit };

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function headerValue(init: RequestInit, name: string): string | null {
  return new Headers(init.headers ?? undefined).get(name);
}

describe("auth-client login (Content-Type regression)", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf-token";
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sends application/json with Accept and CSRF headers and authenticates admin@mova.local", async () => {
    const calls: FetchCall[] = [];
    const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      calls.push({ url: path, init: init ?? {} });
      if (path === "/api/v1/auth/session" && calls.filter((c) => c.url === path).length === 1) {
        return jsonResponse({ authenticated: false, csrf_token: "test-csrf-token" });
      }
      if (path === "/api/v1/auth/login") {
        return jsonResponse({ authenticated: true });
      }
      if (path === "/api/v1/auth/session") {
        return jsonResponse({
          authenticated: true,
          csrf_token: "rotated-csrf-token",
          user: { id: "1", email: "admin@mova.local", full_name: "MOVA Admin" },
          active_tenant: null,
          active_organization: null,
          available_tenants: [],
          permissions: [],
          platform_permissions: [],
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    const session = await login("admin@mova.local", "test-password");

    // End-to-end (mocked API contract): login resolves to authenticated session.
    expect(session.authenticated).toBe(true);
    expect(session.user?.email).toBe("admin@mova.local");

    const loginCall = calls.find((c) => c.url === "/api/v1/auth/login");
    expect(loginCall).toBeDefined();
    // Regression: must be application/json, never the browser default text/plain.
    expect(headerValue(loginCall!.init, "Content-Type")).toBe("application/json");
    expect(headerValue(loginCall!.init, "Accept")).toBe("application/json");
    expect(headerValue(loginCall!.init, "X-CSRFToken")).toBe("test-csrf-token");
    expect(loginCall!.init.method).toBe("POST");
    expect(JSON.parse(String(loginCall!.init.body))).toEqual({
      email: "admin@mova.local",
      password: "test-password",
    });
  });

  it("logout also carries JSON headers when a body is present", async () => {
    const calls: FetchCall[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init: init ?? {} });
        return new Response(null, { status: 204 });
      }),
    );

    await logout();

    expect(calls).toHaveLength(1);
    expect(headerValue(calls[0].init, "Accept")).toBe("application/json");
    // No body on logout, so no Content-Type is forced onto a bodyless request.
    expect(headerValue(calls[0].init, "Content-Type")).toBeNull();
    expect(headerValue(calls[0].init, "X-CSRFToken")).toBe("test-csrf-token");
  });
});
