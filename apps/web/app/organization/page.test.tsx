import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import OrganizationPage from "./page";
import { SessionProvider } from "@/components/session-provider";
import type { SessionState } from "@/lib/auth-client";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/organization",
}));

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const ORG_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

const PROFILE_A = {
  id: ORG_A, name: "Org A", code: "ORGA", status: "active",
  organization_type: "company", registration_number: "REG-1",
  email: "a@example.org", phone: "+265 111",
  address_line1: "1 Main St", address_line2: null, city: "Blantyre",
  region: null, postal_code: null, country: "MW",
  timezone: "Africa/Blantyre", base_currency: "MWK",
  fiscal_year_start_month: 7, locale: "en",
};
const PROFILE_B = {
  ...PROFILE_A, id: ORG_B, name: "Org B", code: "ORGB", email: "b@example.org", city: "Zomba",
};

type Scenario = {
  permissions?: string[];
  profileGetStatus?: number;
  patchStatus?: number;
  patchBody?: unknown;
  deferredProfile?: Promise<Response>;
  failFirstProfileGet?: boolean;
};

function sessionPayload(orgId: string, permissions: string[]): SessionState {
  const isB = orgId === ORG_B;
  return {
    authenticated: true,
    user: { id: "u1", email: "admin@mova.local", full_name: "Ada Admin" },
    active_tenant: { id: TENANT, name: "Tenant A", slug: "tenant-a", status: "active" },
    active_organization: {
      id: orgId, name: isB ? "Org B" : "Org A", code: isB ? "ORGB" : "ORGA", status: "active",
    },
    available_tenants: [
      {
        id: TENANT, name: "Tenant A", slug: "tenant-a",
        organizations: [
          { id: ORG_A, name: "Org A", code: "ORGA", status: "active" },
          { id: ORG_B, name: "Org B", code: "ORGB", status: "active" },
        ],
        permissions,
      },
    ],
    permissions,
    platform_permissions: [],
    context_error: "",
  };
}

function headerOf(init: RequestInit | undefined, name: string): string | null {
  return new Headers(init?.headers ?? undefined).get(name);
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function installFetch(scenario: Scenario) {
  const calls: Array<{ url: string; init: RequestInit; method: string }> = [];
  let profileGetCount = 0;
  const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url);
    const method = init?.method ?? "GET";
    calls.push({ url: path, init: init ?? {}, method });
    if (path === "/api/v1/auth/session") {
      const org = headerOf(init, "X-Organization-ID") ?? ORG_A;
      return jsonResponse(
        sessionPayload(org, scenario.permissions ?? ["organization.read", "organization.update"]),
      );
    }
    if (path === "/api/v1/organization/profile" && method === "GET") {
      profileGetCount += 1;
      if (scenario.deferredProfile) return scenario.deferredProfile;
      if (scenario.failFirstProfileGet && profileGetCount === 1) {
        return jsonResponse({ error: { message: "Server error", details: {} } }, 500);
      }
      if (scenario.profileGetStatus) {
        return jsonResponse(
          { error: { message: scenario.profileGetStatus === 401 ? "Unauthorized" : "Denied", details: {} } },
          scenario.profileGetStatus,
        );
      }
      const org = headerOf(init, "X-Organization-ID");
      return jsonResponse(org === ORG_B ? PROFILE_B : PROFILE_A);
    }
    if (path === "/api/v1/organization/profile" && method === "PATCH") {
      if (scenario.patchStatus === 400) {
        return jsonResponse(
          scenario.patchBody ?? {
            error: {
              message: "Validation failed",
              details: { email: ["Enter a valid email address."] },
            },
          },
          400,
        );
      }
      if (scenario.patchStatus) {
        return jsonResponse({ error: { message: "Denied", details: {} } }, scenario.patchStatus);
      }
      const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      return jsonResponse({ ...PROFILE_A, ...body, id: PROFILE_A.id, code: PROFILE_A.code, status: PROFILE_A.status });
    }
    return jsonResponse({}, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

function renderPage() {
  return render(
    <SessionProvider>
      <OrganizationPage />
    </SessionProvider>,
  );
}

function labeled(name: string): HTMLInputElement {
  const label = screen.getByText(name, { exact: true }).closest("label");
  return label?.querySelector("input") as HTMLInputElement;
}

beforeEach(() => {
  document.cookie = "csrftoken=test-csrf";
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe("Organization profile page", () => {
  it("shows a loading state then renders backend profile values", async () => {
    let resolveProfile!: (r: Response) => void;
    const deferred = new Promise<Response>((resolve) => { resolveProfile = resolve; });
    installFetch({ deferredProfile: deferred });
    renderPage();
    await waitFor(() => expect(screen.getByText(/Loading organization profile/)).toBeTruthy());
    resolveProfile(jsonResponse(PROFILE_A));
    await waitFor(() => expect(labeled("Email").value).toBe("a@example.org"));
    expect(labeled("Organization name").value).toBe("Org A");
    expect(labeled("City").value).toBe("Blantyre");
    expect(labeled("Organization code").value).toBe("ORGA");
    expect(labeled("Organization code").readOnly).toBe(true);
  });

  it("is read-only without update permission and hides Save", async () => {
    installFetch({ permissions: ["organization.read"] });
    renderPage();
    await waitFor(() => expect(labeled("Email").value).toBe("a@example.org"));
    expect(labeled("Email").disabled).toBe(true);
    expect(screen.getByText(/do not have permission to edit it/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Save profile/ })).toBeNull();
  });

  it("denies the page without read permission and does not fetch the profile", async () => {
    const calls = installFetch({ permissions: [] });
    renderPage();
    await waitFor(() => expect(screen.getByText(/do not have permission to view/)).toBeTruthy());
    expect(calls.filter((c) => c.url.includes("organization/profile"))).toHaveLength(0);
  });

  it("saves through PATCH with selector headers and shows success", async () => {
    const calls = installFetch({});
    renderPage();
    await waitFor(() => expect(labeled("Email").value).toBe("a@example.org"));
    fireEvent.change(labeled("Email"), { target: { value: "new@example.org" } });
    fireEvent.change(labeled("City"), { target: { value: "Lilongwe" } });
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    await waitFor(() => expect(screen.getByText("Organization profile saved.")).toBeTruthy());
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch).toBeDefined();
    expect(headerOf(patch?.init, "X-Organization-ID")).toBe(ORG_A);
    expect(headerOf(patch?.init, "X-CSRFToken")).toBe("test-csrf");
    const body = JSON.parse(String(patch?.init.body));
    expect(body.email).toBe("new@example.org");
    expect(body).not.toHaveProperty("code");
    expect(body).not.toHaveProperty("tenant_id");
  });

  it("displays field validation errors from the API", async () => {
    installFetch({ patchStatus: 400 });
    renderPage();
    await waitFor(() => expect(labeled("Email").value).toBe("a@example.org"));
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    await waitFor(() => expect(screen.getByText("Enter a valid email address.")).toBeTruthy());
  });

  it("shows an API error state and recovers on retry", async () => {
    installFetch({ failFirstProfileGet: true });
    renderPage();
    await waitFor(() => expect(screen.getByText(/Could not load the organization profile/)).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(labeled("Email").value).toBe("a@example.org"));
  });

  it("clears stale data and loads the new organization on context change", async () => {
    const calls = installFetch({});
    renderPage();
    await waitFor(() => expect(labeled("Organization name").value).toBe("Org A"));
    fireEvent.change(screen.getByLabelText("Organization"), { target: { value: ORG_B } });
    await waitFor(() => expect(labeled("Organization name").value).toBe("Org B"));
    expect(labeled("Email").value).toBe("b@example.org");
    const profileGets = calls.filter((c) => c.url.includes("organization/profile") && c.method === "GET");
    expect(headerOf(profileGets[profileGets.length - 1].init, "X-Organization-ID")).toBe(ORG_B);
  });
});
