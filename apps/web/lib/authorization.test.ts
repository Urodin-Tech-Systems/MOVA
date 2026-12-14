import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchRoles, proposeBoundaryChange } from "./authorization";

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const SEL = { tenantId: TENANT, organizationId: ORG };

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("authorization client", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf";
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetchRoles sends context selectors and unwraps results", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init: init ?? {} });
        return jsonResponse({
          results: [
            {
              id: "r1",
              code: "viewer",
              name: "Viewer",
              description: "",
              status: "active",
              is_system: false,
              version: 2,
              organization_id: ORG,
              permission_codes: ["organization.read"],
              permissions: [
                { code: "organization.read", is_sensitive: false, inheritance: "read" },
              ],
            },
          ],
        });
      }),
    );
    const roles = await fetchRoles(SEL);
    expect(roles[0].code).toBe("viewer");
    expect(roles[0].permissions?.[0].inheritance).toBe("read");
    const headers = new Headers(calls[0].init.headers ?? undefined);
    expect(headers.get("X-Tenant-ID")).toBe(TENANT);
    expect(headers.get("X-Organization-ID")).toBe(ORG);
  });

  it("proposeBoundaryChange posts a sensitive_boundary proposal with CSRF", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init: init ?? {} });
        return jsonResponse({ id: "g1", status: "pending" }, 202);
      }),
    );
    await proposeBoundaryChange(SEL, {
      unit_id: "11111111-1111-4111-8111-111111111111",
      sensitive_boundary: true,
      reason: "Protect payroll unit",
    });
    expect(calls[0].url).toContain("/api/v1/authorization/governance-changes");
    expect(calls[0].init.method).toBe("POST");
    const headers = new Headers(calls[0].init.headers ?? undefined);
    expect(headers.get("X-CSRFToken")).toBe("test-csrf");
    expect(JSON.parse(String(calls[0].init.body))).toMatchObject({
      change_type: "sensitive_boundary",
      sensitive_boundary: true,
    });
  });
});
