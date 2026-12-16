import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import RolesPage from "./page";
import { SessionProvider } from "@/components/session-provider";
import type { SessionState } from "@/lib/auth-client";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/authorization/roles",
}));

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";

function sessionPayload(permissions: string[]): SessionState {
  return {
    authenticated: true,
    user: { id: "u1", email: "admin@mova.local", full_name: "Ada Admin" },
    active_tenant: { id: TENANT, name: "Tenant A", slug: "tenant-a", status: "active" },
    active_organization: { id: ORG, name: "Org A", code: "ORGA", status: "active" },
    available_tenants: [
      {
        id: TENANT,
        name: "Tenant A",
        slug: "tenant-a",
        organizations: [{ id: ORG, name: "Org A", code: "ORGA", status: "active" }],
        permissions,
      },
    ],
    permissions,
    platform_permissions: [],
    context_error: "",
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function installFetch(permissions: string[]) {
  const calls: Array<{ url: string; method: string }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      const method = init?.method ?? "GET";
      calls.push({ url: path, method });
      if (path.includes("/auth/")) return jsonResponse(sessionPayload(permissions));
      if (path.includes("/permissions")) {
        return jsonResponse({
          results: [
            {
              code: "organization.read",
              module: "organization",
              name: "Read organization",
              description: "",
              is_sensitive: false,
              requires_organization: true,
              is_platform: false,
              inheritance: "read",
            },
          ],
        });
      }
      if (path.includes("/roles")) {
        return jsonResponse({
          results: [
            {
              id: "r1",
              code: "viewer",
              name: "Viewer",
              description: "",
              status: "active",
              is_system: false,
              version: 1,
              organization_id: ORG,
              permission_codes: ["organization.read"],
              permissions: [
                { code: "organization.read", is_sensitive: false, inheritance: "read" },
              ],
            },
          ],
        });
      }
      if (path.includes("/members")) {
        return jsonResponse([
          { id: "u1", membership_id: "tm1", email: "admin@mova.local", full_name: "Ada" },
        ]);
      }
      if (path.includes("/units")) {
        return jsonResponse([
          {
            id: "unit1",
            code: "FIN",
            name: "Finance",
            unit_type: "department",
            status: "active",
            organization_id: ORG,
            parent_unit_id: null,
          },
        ]);
      }
      return jsonResponse({ results: [] });
    }),
  );
  return calls;
}

function renderPage() {
  return render(
    <SessionProvider>
      <RolesPage />
    </SessionProvider>,
  );
}

describe("roles page", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf";
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("denies presentation when role read permission is absent", async () => {
    const calls = installFetch([]);
    renderPage();
    expect(
      await screen.findByText(/does not have permission to read roles/i),
    ).toBeTruthy();
    expect(calls.some((c) => c.url.includes("/roles"))).toBe(false);
  });

  it("renders roles with inheritance badges for permitted users", async () => {
    installFetch([
      "authorization.role.read",
      "authorization.role.manage",
      "authorization.assignment.read",
      "authorization.assignment.manage",
    ]);
    renderPage();
    expect((await screen.findAllByText(/Viewer \(viewer\)/)).length).toBeGreaterThan(0);
    await waitFor(() =>
      expect(screen.getAllByText(/inheritance: read/).length).toBeGreaterThan(0),
    );
    expect(screen.getByRole("button", { name: "Create role" })).toBeTruthy();
  });
});
