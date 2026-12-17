import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  StructureRequestError,
  createAssignment,
  createUnit,
  fetchTree,
  moveUnit,
} from "./structure";

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const SEL = { tenantId: TENANT, organizationId: ORG };

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function headerValue(init: RequestInit, name: string): string | null {
  return new Headers(init.headers ?? undefined).get(name);
}

describe("structure client", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf";
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetchTree sends selectors and at_date", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init: init ?? {} });
        return jsonResponse({ at: "2026-01-01T00:00:00Z", tree: [] });
      }),
    );
    await fetchTree(SEL, "2026-01-01");
    expect(calls[0].url).toBe("/api/v1/organization/structure/tree?at_date=2026-01-01");
    expect(headerValue(calls[0].init, "X-Organization-ID")).toBe(ORG);
    expect(headerValue(calls[0].init, "X-CSRFToken")).toBeNull();
  });

  it("createUnit posts JSON with CSRF", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init: init ?? {} });
        return jsonResponse({ id: "u1", code: "FIN", name: "Finance" }, 201);
      }),
    );
    await createUnit(SEL, { code: "FIN", name: "Finance", unit_type: "department" });
    expect(calls[0].url).toBe("/api/v1/organization/units");
    expect(calls[0].init.method).toBe("POST");
    expect(headerValue(calls[0].init, "X-CSRFToken")).toBe("test-csrf");
    expect(JSON.parse(String(calls[0].init.body))).toEqual({
      code: "FIN",
      name: "Finance",
      unit_type: "department",
    });
  });

  it("moveUnit posts to the move endpoint", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ id: "u1" })),
    );
    await moveUnit(SEL, "u1", { parent_unit_id: "u2", reason: "reorg" });
    const call = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(String(call[0])).toBe("/api/v1/organization/units/u1/move");
  });

  it("createAssignment surfaces API error message and status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(
          { error: { code: "validation_error", message: "Overlapping assignment exists." } },
          400,
        ),
      ),
    );
    await expect(
      createAssignment(SEL, { user_id: "a", unit_id: "b", kind: "member", is_primary: true }),
    ).rejects.toMatchObject({ status: 400, message: "Overlapping assignment exists." });
    await expect(
      createAssignment(SEL, { user_id: "a", unit_id: "b", kind: "member", is_primary: true }),
    ).rejects.toBeInstanceOf(StructureRequestError);
  });
});
