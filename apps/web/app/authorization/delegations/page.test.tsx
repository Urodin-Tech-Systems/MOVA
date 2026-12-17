import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import DelegationsPage from "./page";
import { SessionProvider } from "@/components/session-provider";
import type { SessionState } from "@/lib/auth-client";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/authorization/delegations",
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
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function grantFixture(overrides: Record<string, unknown>) {
  return {
    id: "g1",
    organization_id: ORG,
    delegator_id: "u2",
    delegator_email: "bob@mova.local",
    recipient_id: "u1",
    recipient_email: "admin@mova.local",
    source_assignment_id: "a1",
    scope: { type: "organization", organization_id: ORG, unit_id: null, unit_code: null },
    permission_codes: ["organization.site.read"],
    sensitive_permission_codes: [],
    has_sensitive_permissions: false,
    status: "pending",
    lifecycle_state: "awaiting_acceptance",
    acceptance_required: true,
    accepted_by_id: null,
    accepted_at: null,
    governance_change_id: null,
    governance_status: null,
    governance_approved_by_id: null,
    governance_approved_at: null,
    suspended_by_id: null,
    suspended_at: null,
    revoked_by_id: null,
    revoked_at: null,
    withdrawn_by_id: null,
    withdrawn_at: null,
    status_reason: "",
    effective_from: "2026-12-15T00:00:00Z",
    expires_at: "2027-01-01T00:00:00Z",
    reason: "Cover",
    created_by_id: "u2",
    version: 1,
    created_at: "2026-12-15T00:00:00Z",
    updated_at: "2026-12-15T00:00:00Z",
    ...overrides,
  };
}

const AWAITING = grantFixture({});
const WITHDRAWN = grantFixture({
  id: "g3",
  status: "withdrawn",
  lifecycle_state: "withdrawn",
  withdrawn_by_id: "u2",
  withdrawn_at: "2026-12-17T09:00:00Z",
});

const SENSITIVE = grantFixture({
  id: "g2",
  delegator_id: "u1",
  delegator_email: "admin@mova.local",
  recipient_id: "u2",
  recipient_email: "bob@mova.local",
  permission_codes: ["organization.site.create"],
  sensitive_permission_codes: ["organization.site.create"],
  has_sensitive_permissions: true,
  lifecycle_state: "awaiting_both",
  governance_change_id: "c1",
  governance_status: "pending",
});

function installFetch(permissions: string[], grants: unknown[]) {
  const calls: Array<{ url: string; method: string }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      const method = init?.method ?? "GET";
      calls.push({ url: path, method });
      if (path.includes("/auth/")) return jsonResponse(sessionPayload(permissions));
      if (path.includes("/delegation-grants/") && path.includes("/accept")) {
        return jsonResponse({ ...AWAITING, status: "active", lifecycle_state: "active", accepted_at: "2026-12-15T01:00:00Z", accepted_by_id: "u1", version: 3 });
      }
      if (path.includes("/delegation-grants")) {
        return jsonResponse({ results: grants });
      }
      if (path.includes("/members")) {
        return jsonResponse([
          { id: "u1", membership_id: "tm1", email: "admin@mova.local", full_name: "Ada" },
          { id: "u2", membership_id: "tm2", email: "bob@mova.local", full_name: "Bob" },
        ]);
      }
      if (path.includes("/units")) {
        return jsonResponse([
          { id: "unit1", code: "FIN", name: "Finance", unit_type: "department", status: "active", organization_id: ORG, parent_unit_id: null },
        ]);
      }
      if (path.includes("/assignments")) {
        return jsonResponse({
          results: [
            {
              id: "a1", membership_id: "tm1", user_id: "u1", user_email: "admin@mova.local",
              role_id: "r1", role_code: "owner", version: 1,
              scope: { type: "tenant", organization_id: null, unit_id: null, unit_code: null },
              status: "active", effective_from: null, effective_to: null, reason: "", source: "seed",
            },
          ],
        });
      }
      if (path.includes("/roles")) {
        return jsonResponse({
          results: [
            {
              id: "r1", code: "owner", name: "Owner", description: "", status: "active",
              is_system: true, version: 1, organization_id: null,
              permission_codes: ["organization.site.read", "organization.site.create"],
            },
          ],
        });
      }
      if (path.includes("/permissions")) {
        return jsonResponse({
          results: [
            { code: "organization.site.read", module: "organization", name: "Read sites", description: "", is_sensitive: false, requires_organization: true, is_platform: false, inheritance: "read" },
            { code: "organization.site.create", module: "organization", name: "Create sites", description: "", is_sensitive: true, requires_organization: true, is_platform: false, inheritance: "none" },
          ],
        });
      }
      return jsonResponse({ results: [] });
    }),
  );
  return calls;
}

function renderPage() {
  return render(
    <SessionProvider>
      <DelegationsPage />
    </SessionProvider>,
  );
}

describe("delegations page", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf";
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders lifecycle states, create form and party/manager actions", async () => {
    installFetch(
      ["authorization.delegation.read", "authorization.delegation.manage"],
      [AWAITING, SENSITIVE, WITHDRAWN],
    );
    renderPage();
    expect(await screen.findByText("Awaiting acceptance")).toBeTruthy();
    expect(screen.getByText("Awaiting acceptance and governance approval")).toBeTruthy();
    expect(screen.getAllByText("Withdrawn").length).toBeGreaterThan(0);
    expect(screen.getByText(/Sensitive/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Create grant" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Accept" })).toBeTruthy();
    // sensitive grant is pending: revocable by a manager, not suspendable
    expect(screen.queryByRole("button", { name: "Suspend" })).toBeNull();
    expect(screen.getAllByRole("button", { name: "Revoke" }).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Withdraw" })).toBeTruthy();
  });

  it("acceptance posts to the recipient acceptance endpoint", async () => {
    const calls = installFetchNow(["authorization.delegation.read"], [AWAITING]);
    renderPage();
    const accept = await screen.findByRole("button", { name: "Accept" });
    fireEvent.click(accept);
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.url.includes("/accept"))).toBe(true),
    );
    expect(await screen.findByText("Grant accepted.")).toBeTruthy();
  });

  it("hides management controls without delegation.manage", async () => {
    installFetch([], [AWAITING]);
    renderPage();
    expect(await screen.findByText("Awaiting acceptance")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Create grant" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Revoke" })).toBeNull();
    expect(screen.getByRole("button", { name: "Accept" })).toBeTruthy();
  });

  it("shows an empty state when no grants are visible", async () => {
    installFetch([], []);
    renderPage();
    expect(await screen.findByText("No delegation grants found.")).toBeTruthy();
  });
});

function installFetchNow(permissions: string[], grants: unknown[]) {
  return installFetch(permissions, grants);
}
