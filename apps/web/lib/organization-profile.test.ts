import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  fetchOrganizationProfile,
  updateOrganizationProfile,
} from "./organization-profile";

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function headerValue(init: RequestInit, name: string): string | null {
  return new Headers(init.headers ?? undefined).get(name);
}

describe("organization-profile client", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf";
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sends server-verified selectors on GET and returns the profile", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init: init ?? {} });
        return jsonResponse({ id: ORG, name: "Org A", code: "ORGA", status: "active" });
      }),
    );
    const profile = await fetchOrganizationProfile({ tenantId: TENANT, organizationId: ORG });
    expect(profile.name).toBe("Org A");
    expect(calls[0].url).toBe("/api/v1/organization/profile");
    expect(headerValue(calls[0].init, "X-Tenant-ID")).toBe(TENANT);
    expect(headerValue(calls[0].init, "X-Organization-ID")).toBe(ORG);
    expect(headerValue(calls[0].init, "Content-Type")).toBeNull();
  });

  it("PATCHes with CSRF and JSON headers and only the supplied fields", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init: init ?? {} });
        return jsonResponse({ id: ORG, name: "Org A", code: "ORGA", status: "active", email: "a@example.org" });
      }),
    );
    await updateOrganizationProfile(
      { tenantId: TENANT, organizationId: ORG },
      { email: "a@example.org", fiscal_year_start_month: 4 },
    );
    expect(calls[0].init.method).toBe("PATCH");
    expect(headerValue(calls[0].init, "Content-Type")).toBe("application/json");
    expect(headerValue(calls[0].init, "X-CSRFToken")).toBe("test-csrf");
    expect(JSON.parse(String(calls[0].init.body))).toEqual({
      email: "a@example.org",
      fiscal_year_start_month: 4,
    });
  });

  it("flattens field validation errors from the API envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(
          {
            error: {
              code: "validation_error",
              message: "Validation failed",
              details: { email: ["Enter a valid email address."] },
            },
          },
          400,
        ),
      ),
    );
    await expect(
      updateOrganizationProfile({ organizationId: ORG }, { email: "bad" }),
    ).rejects.toMatchObject({
      status: 400,
      fieldErrors: { email: "Enter a valid email address." },
    });
  });
});
