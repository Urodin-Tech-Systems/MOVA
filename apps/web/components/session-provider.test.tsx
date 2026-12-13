import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SessionProvider, useSession } from "@/components/session-provider";
import type { SessionState } from "@/lib/auth-client";

const TENANT_A = "11111111-1111-4111-8111-111111111111";
const TENANT_B = "22222222-2222-4222-8222-222222222222";
const ORG_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const ORG_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const FOREIGN = "99999999-9999-4999-8999-999999999999";

function authenticatedPayload(overrides: Partial<SessionState> = {}): SessionState {
  return {
    authenticated: true,
    user: { id: "u1", email: "admin@mova.local", full_name: "Ada Admin" },
    active_tenant: { id: TENANT_A, name: "Tenant A", slug: "tenant-a", status: "active" },
    active_organization: { id: ORG_A, name: "Org A", code: "ORGA", status: "active" },
    available_tenants: [
      {
        id: TENANT_A,
        name: "Tenant A",
        slug: "tenant-a",
        organizations: [
          { id: ORG_A, name: "Org A", code: "ORGA", status: "active" },
          { id: ORG_B, name: "Org B", code: "ORGB", status: "active" },
        ],
        permissions: ["tenant.read"],
      },
      {
        id: TENANT_B,
        name: "Tenant B",
        slug: "tenant-b",
        organizations: [{ id: ORG_B, name: "Org B", code: "ORGB", status: "active" }],
        permissions: ["tenant.read", "audit.read"],
      },
    ],
    permissions: ["tenant.read", "organization.site.read"],
    platform_permissions: [],
    context_error: "",
    ...overrides,
  };
}

type FetchHandler = (url: string, init: RequestInit) => Promise<Response> | Response;

function installFetchMock(handler: FetchHandler) {
  const mock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === "string" ? input : input.toString();
    return handler(url, init);
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function Probe() {
  const {
    status,
    session,
    errorKind,
    contextEpoch,
    refresh,
    selectContext,
    logout,
  } = useSession();
  return (
    <div>
      <p data-testid="status">{status}</p>
      <p data-testid="error-kind">{errorKind ?? "none"}</p>
      <p data-testid="email">{session?.user?.email ?? "no-session"}</p>
      <p data-testid="tenant">{session?.active_tenant?.name ?? "no-tenant"}</p>
      <p data-testid="permissions">{(session?.permissions ?? []).join(",")}</p>
      <p data-testid="epoch">{contextEpoch}</p>
      <button type="button" onClick={() => void refresh()}>
        refresh
      </button>
      <button type="button" onClick={() => void logout()}>
        logout
      </button>
      <button
        type="button"
        onClick={() => void selectContext({ tenantId: TENANT_B, organizationId: ORG_B })}
      >
        switch-b
      </button>
      <button
        type="button"
        onClick={() => void selectContext({ tenantId: FOREIGN })}
      >
        switch-foreign
      </button>
    </div>
  );
}

function renderProbe() {
  return render(
    <SessionProvider>
      <Probe />
    </SessionProvider>,
  );
}

describe("SessionProvider", () => {
  it("shows loading while the initial session request is pending", () => {
    installFetchMock(() => new Promise<Response>(() => {}));
    renderProbe();
    expect(screen.getByTestId("status")).toHaveTextContent("loading");
  });

  it("resolves to authenticated with the server session payload", async () => {
    installFetchMock(() => jsonResponse(authenticatedPayload()));
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    expect(screen.getByTestId("email")).toHaveTextContent("admin@mova.local");
    expect(screen.getByTestId("tenant")).toHaveTextContent("Tenant A");
    expect(screen.getByTestId("permissions")).toHaveTextContent("tenant.read");
  });

  it("resolves to anonymous for an unauthenticated payload", async () => {
    installFetchMock(() => jsonResponse({ authenticated: false }));
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("anonymous"));
    expect(screen.getByTestId("email")).toHaveTextContent("no-session");
  });

  it("treats a 401 response as explicit unauthenticated state", async () => {
    installFetchMock(() => jsonResponse({ detail: "unauthenticated" }, 401));
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("anonymous"));
  });

  it("shows a recoverable error on network failure and recovers on refresh", async () => {
    let fail = true;
    installFetchMock(() => {
      if (fail) throw new TypeError("network down");
      return jsonResponse(authenticatedPayload());
    });
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("error"));
    expect(screen.getByTestId("error-kind")).toHaveTextContent("network");
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "refresh" }));
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
  });

  it("shows a recoverable server error on 5xx without clearing to anonymous", async () => {
    installFetchMock(() => jsonResponse({ detail: "boom" }, 503));
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("error"));
    expect(screen.getByTestId("error-kind")).toHaveTextContent("server");
  });

  it("keeps the session on 403 (authorization denial is not expiry)", async () => {
    let calls = 0;
    installFetchMock(() => {
      calls += 1;
      return calls === 1
        ? jsonResponse(authenticatedPayload())
        : jsonResponse({ detail: "forbidden" }, 403);
    });
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    fireEvent.click(screen.getByRole("button", { name: "refresh" }));
    await waitFor(() => expect(screen.getByTestId("error-kind")).toHaveTextContent("forbidden"));
    expect(screen.getByTestId("status")).toHaveTextContent("authenticated");
    expect(screen.getByTestId("email")).toHaveTextContent("admin@mova.local");
  });

  it("clears authentication when a refresh reports the session expired", async () => {
    let calls = 0;
    installFetchMock(() => {
      calls += 1;
      return calls === 1
        ? jsonResponse(authenticatedPayload())
        : jsonResponse({ authenticated: false });
    });
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    fireEvent.click(screen.getByRole("button", { name: "refresh" }));
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("anonymous"));
    expect(screen.getByTestId("email")).toHaveTextContent("no-session");
  });

  it("switches context via server selectors, refetches, and invalidates the old context", async () => {
    const seenHeaders: Array<Record<string, string>> = [];
    installFetchMock((_url, init) => {
      // Headers are case-insensitive; read via the Headers API (apiFetch now
      // normalises merged headers through Headers, whose entries are lowercase).
      const headers = new Headers(init.headers ?? undefined);
      seenHeaders.push({
        "X-Tenant-ID": headers.get("X-Tenant-ID") ?? "",
        "X-Organization-ID": headers.get("X-Organization-ID") ?? "",
      });
      if (headers.get("X-Tenant-ID") === TENANT_B) {
        return jsonResponse(
          authenticatedPayload({
            active_tenant: { id: TENANT_B, name: "Tenant B", slug: "tenant-b", status: "active" },
            active_organization: { id: ORG_B, name: "Org B", code: "ORGB", status: "active" },
            permissions: ["audit.read"],
          }),
        );
      }
      return jsonResponse(authenticatedPayload());
    });
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    fireEvent.click(screen.getByRole("button", { name: "switch-b" }));
    await waitFor(() => expect(screen.getByTestId("tenant")).toHaveTextContent("Tenant B"));
    expect(seenHeaders.some((h) => h["X-Tenant-ID"] === TENANT_B && h["X-Organization-ID"] === ORG_B)).toBe(true);
    expect(screen.getByTestId("epoch")).toHaveTextContent("1");
    expect(screen.getByTestId("permissions")).toHaveTextContent("audit.read");
    expect(screen.getByTestId("permissions")).not.toHaveTextContent("organization.site.read");
  });

  it("rejects selectors that are not supplied by the server", async () => {
    const mock = installFetchMock(() => jsonResponse(authenticatedPayload()));
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    const callsBefore = mock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "switch-foreign" }));
    await waitFor(() => expect(screen.getByTestId("tenant")).toHaveTextContent("Tenant A"));
    expect(mock.mock.calls.length).toBe(callsBefore);
    expect(screen.getByTestId("epoch")).toHaveTextContent("0");
  });

  it("represents an authenticated user with no available tenant", async () => {
    installFetchMock(() =>
      jsonResponse(
        authenticatedPayload({
          active_tenant: null,
          active_organization: null,
          available_tenants: [],
          permissions: [],
        }),
      ),
    );
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    expect(screen.getByTestId("tenant")).toHaveTextContent("no-tenant");
  });

  it("clears all session state on successful logout", async () => {
    installFetchMock((url) => {
      if (url.includes("/auth/logout")) return new Response(null, { status: 204 });
      return jsonResponse(authenticatedPayload());
    });
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    fireEvent.click(screen.getByRole("button", { name: "logout" }));
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("anonymous"));
    expect(screen.getByTestId("email")).toHaveTextContent("no-session");
  });

  it("retains the session and surfaces the error when logout fails recoverably", async () => {
    installFetchMock((url) => {
      if (url.includes("/auth/logout")) return jsonResponse({ detail: "boom" }, 500);
      return jsonResponse(authenticatedPayload());
    });
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    fireEvent.click(screen.getByRole("button", { name: "logout" }));
    await waitFor(() => expect(screen.getByTestId("error-kind")).toHaveTextContent("server"));
    expect(screen.getByTestId("status")).toHaveTextContent("authenticated");
    expect(screen.getByTestId("email")).toHaveTextContent("admin@mova.local");
  });
});
