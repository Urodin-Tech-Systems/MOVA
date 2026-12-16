import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import StructurePage from "./page";
import { SessionProvider } from "@/components/session-provider";
import type { SessionState } from "@/lib/auth-client";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/organization/structure",
}));

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const ROOT = "root-id";
const FIN = "fin-id";

function sessionPayload(permissions: string[]): SessionState {
  return {
    authenticated: true,
    user: { id: "u1", email: "admin@mova.local", full_name: "Ada Admin" },
    active_tenant: { id: TENANT, name: "Tenant A", slug: "tenant-a", status: "active" },
    active_organization: {
      id: ORG,
      name: "Org A",
      code: "ORGA",
      status: "active",
    },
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
      if (path.includes("/structure/tree")) {
        return jsonResponse({
          at: "2026-12-14T00:00:00Z",
          tree: [
            {
              id: ROOT,
              code: "ROOT",
              name: "Org A",
              unit_type: "legal_entity",
              status: "active",
              children: [
                {
                  id: FIN,
                  code: "FIN",
                  name: "Finance",
                  unit_type: "department",
                  status: "active",
                  children: [],
                },
              ],
            },
          ],
        });
      }
      if (path.includes("/unit-types")) {
        return jsonResponse([{ code: "department", label: "Department", can_contain: true, is_cost_bearing: true, is_location: false }]);
      }
      if (path.includes("/members")) {
        return jsonResponse([{ id: "u1", email: "admin@mova.local", full_name: "Ada Admin" }]);
      }
      if (path.includes("/units") && method === "POST") {
        return jsonResponse({ id: "new-id", code: "NEW", name: "New Unit", unit_type: "department", status: "active", organization_id: ORG, parent_unit_id: ROOT }, 201);
      }
      if (path.includes("/units")) {
        return jsonResponse([
          { id: ROOT, code: "ROOT", name: "Org A", unit_type: "legal_entity", status: "active", organization_id: ORG, parent_unit_id: null },
          { id: FIN, code: "FIN", name: "Finance", unit_type: "department", status: "active", organization_id: ORG, parent_unit_id: ROOT },
        ]);
      }
      return jsonResponse([]);
    }),
  );
  return calls;
}

function renderPage() {
  return render(
    <SessionProvider>
      <StructurePage />
    </SessionProvider>,
  );
}

describe("structure page", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf";
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("denies presentation when structure read permission is absent", async () => {
    const calls = installFetch([]);
    renderPage();
    expect(
      await screen.findByText(/does not have permission to read the organizational structure/i),
    ).toBeTruthy();
    expect(calls.some((c) => c.url.includes("/units"))).toBe(false);
  });

  it("renders the tree and management form for permitted users", async () => {
    installFetch([
      "organization.structure.read",
      "organization.structure.manage",
      "organization.unit_assignment.read",
      "organization.unit_assignment.manage",
    ]);
    renderPage();
    expect(await screen.findByText("Finance")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Create unit" })).toBeTruthy();
    await waitFor(() =>
      expect(screen.getAllByText(/Unit assignments|No assignments recorded/).length).toBeGreaterThan(0),
    );
  });

  it("read-only users see the tree without management controls", async () => {
    installFetch(["organization.structure.read"]);
    renderPage();
    expect(await screen.findByText("Finance")).toBeTruthy();
    expect(screen.queryByText("Create unit")).toBeNull();
  });

  it("creates a unit through the form", async () => {
    const calls = installFetch([
      "organization.structure.read",
      "organization.structure.manage",
    ]);
    renderPage();
    expect(await screen.findByText("Finance")).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/^Code$/), { target: { value: "NEW" } });
    fireEvent.change(screen.getByLabelText(/^Name$/), { target: { value: "New Unit" } });
    fireEvent.click(screen.getByRole("button", { name: "Create unit" }));
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes("/units") && c.method === "POST")).toBe(true),
    );
  });
});
