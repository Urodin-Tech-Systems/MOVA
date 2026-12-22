import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import AppShell from "@/components/app-shell";
import { SessionProvider } from "@/components/session-provider";
import type { SessionState } from "@/lib/auth-client";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/",
}));

const TENANT_A = "11111111-1111-4111-8111-111111111111";
const ORG_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const ORG_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

function payload(overrides: Partial<SessionState> = {}): SessionState {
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
        permissions: ["organization.site.read"],
      },
    ],
    permissions: ["organization.site.read", "organization.read"],
    platform_permissions: [],
    context_error: "",
    ...overrides,
  };
}

function installSessionFetch(body: SessionState) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    ),
  );
}

function renderShell() {
  return render(
    <SessionProvider>
      <AppShell>
        <p>dashboard content</p>
      </AppShell>
    </SessionProvider>,
  );
}

describe("AppShell", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders permission-aware navigation from server-granted permissions", async () => {
    installSessionFetch(payload());
    renderShell();
    await waitFor(() => expect(screen.getByText("dashboard content")).toBeTruthy());
    const nav = within(screen.getByRole("navigation", { name: "Primary" }));
    // Granted permissions: Sites and Organization entries are presented.
    expect(nav.getByText("Sites")).toBeTruthy();
    const organizationLink = nav.getByText("Organization");
    expect(organizationLink).toBeTruthy();
    expect(organizationLink.closest("a")?.getAttribute("href")).toBe("/organization");
    // Not granted: Audit and Roles entries stay hidden (backend still enforces).
    expect(nav.queryByText("Audit")).toBeNull();
    expect(nav.queryByText("Roles & assignments")).toBeNull();
    // Dashboard is available to any authenticated user.
    expect(nav.getByText("Dashboard")).toBeTruthy();
  });

  it("offers only server-supplied tenants and organizations in the selectors", async () => {
    installSessionFetch(payload());
    renderShell();
    await waitFor(() => expect(screen.getByText("dashboard content")).toBeTruthy());
    const tenantSelect = screen.getByLabelText("Tenant") as HTMLSelectElement;
    const orgSelect = screen.getByLabelText("Organization") as HTMLSelectElement;
    expect(Array.from(tenantSelect.options).map((o) => o.text)).toEqual(["Tenant A"]);
    expect(Array.from(orgSelect.options).map((o) => o.text)).toEqual(["Org A", "Org B"]);
    expect(screen.getByText("admin@mova.local")).toBeTruthy();
    expect(screen.getAllByText("Sign out").length).toBeGreaterThan(0);
  });

  it("shows a no-access state with sign-out when no tenant is available", async () => {
    installSessionFetch(
      payload({
        active_tenant: null,
        active_organization: null,
        available_tenants: [],
        permissions: [],
      }),
    );
    renderShell();
    await waitFor(() => expect(screen.getByText("No access yet")).toBeTruthy());
    expect(screen.queryByText("dashboard content")).toBeNull();
    expect(screen.getAllByText("Sign out").length).toBeGreaterThan(0);
  });

  it("hides the Workflows entry without workflow.definition.read", async () => {
    installSessionFetch(payload());
    renderShell();
    await waitFor(() => expect(screen.getByText("dashboard content")).toBeTruthy());
    const nav = within(screen.getByRole("navigation", { name: "Primary" }));
    expect(nav.queryByText("Workflows")).toBeNull();
  });

  it("shows the Workflows entry to users with workflow.definition.read", async () => {
    installSessionFetch(
      payload({ permissions: ["organization.site.read", "organization.read", "workflow.definition.read"] }),
    );
    renderShell();
    await waitFor(() => expect(screen.getByText("dashboard content")).toBeTruthy());
    const nav = within(screen.getByRole("navigation", { name: "Primary" }));
    const link = nav.getByText("Workflows");
    expect(link.closest("a")?.getAttribute("href")).toBe("/workflows");
  });

  it("prompts for organization selection when several organizations exist and none is active", async () => {
    installSessionFetch(payload({ active_organization: null }));
    renderShell();
    await waitFor(() => expect(screen.getByText("Select an organization")).toBeTruthy());
  });
});
