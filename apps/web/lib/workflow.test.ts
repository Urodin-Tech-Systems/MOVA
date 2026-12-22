import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  WorkflowRequestError,
  createWorkflowDefinition,
  fetchWorkflowDefinitions,
  fetchWorkflowGovernance,
  simulateWorkflowVersion,
} from "./workflow";

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const selectors = { tenantId: TENANT, organizationId: ORG };

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("workflow API client", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=client-csrf";
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("sends context selector headers on reads without a CSRF header", async () => {
    const fetchMock = vi.fn(async () => response({ results: [] }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(fetchWorkflowDefinitions(selectors)).resolves.toEqual([]);
    const [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/v1/workflows");
    expect(init.method).toBeUndefined();
    expect(init.headers).toMatchObject({
      "x-tenant-id": TENANT,
      "x-organization-id": ORG,
      accept: "application/json",
    });
    expect((init.headers as Record<string, string>)["content-type"]).toBeUndefined();
    expect((init.headers as Record<string, string>)["x-csrftoken"]).toBeUndefined();
  });

  it("sends JSON, CSRF and selector headers on mutations", async () => {
    const fetchMock = vi.fn(async () =>
      response({ id: "d1", code: "PURCHASE" }, 201),
    );
    vi.stubGlobal("fetch", fetchMock);
    await createWorkflowDefinition(selectors, {
      code: "PURCHASE",
      domain: "procurement",
      transaction_type: "purchase",
      name: "Purchase approval",
      description: "",
    });
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(init.headers).toMatchObject({
      "x-tenant-id": TENANT,
      "x-organization-id": ORG,
      "x-csrftoken": "client-csrf",
      "content-type": "application/json",
    });
    expect(JSON.parse(String(init.body))).toMatchObject({ code: "PURCHASE" });
  });

  it("appends organisation and repeated change_type filters to the governance query", async () => {
    const fetchMock = vi.fn(async () => response({ results: [] }));
    vi.stubGlobal("fetch", fetchMock);
    await fetchWorkflowGovernance(selectors, {
      organizationId: ORG,
      changeTypes: ["workflow_publish", "workflow_activate"],
    });
    const [path] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const url = new URL(path, "http://localhost");
    expect(url.pathname).toBe("/api/v1/authorization/governance-changes");
    expect(url.searchParams.get("organization_id")).toBe(ORG);
    expect(url.searchParams.getAll("change_type")).toEqual([
      "workflow_publish",
      "workflow_activate",
    ]);

    await fetchWorkflowGovernance(selectors);
    const [plain] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(plain).toBe("/api/v1/authorization/governance-changes");
  });

  it("maps backend error payloads and preserves details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        response(
          {
            error: {
              code: "invalid_configuration",
              message: "Workflow configuration did not pass validation.",
              details: [{ code: "stage.missing", path: "stages", message: "Missing stage." }],
            },
          },
          400,
        ),
      ),
    );
    await expect(fetchWorkflowDefinitions(selectors)).rejects.toMatchObject({
      name: "WorkflowRequestError",
      status: 400,
      message: "Workflow configuration did not pass validation.",
      details: [{ code: "stage.missing", path: "stages", message: "Missing stage." }],
    });
  });

  it("uses status-specific fallback messages when the error payload has no message", async () => {
    for (const [status, expected] of [
      [401, "Your session has expired. Sign in again."],
      [403, "You do not have permission to perform this action."],
      [409, "This record changed. Reload and try again."],
      [500, "The workflow request could not be completed."],
    ] as const) {
      vi.stubGlobal("fetch", vi.fn(async () => response({ error: {} }, status)));
      await expect(fetchWorkflowDefinitions(selectors)).rejects.toMatchObject({
        status,
        message: expected,
      });
    }
  });

  it("wraps network failures in a WorkflowRequestError without a status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("network down");
      }),
    );
    const error = await fetchWorkflowDefinitions(selectors).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(WorkflowRequestError);
    expect((error as WorkflowRequestError).message).toBe("Network request failed");
    expect((error as WorkflowRequestError).status).toBeUndefined();
  });

  it("posts simulation input to the version simulate endpoint", async () => {
    const fetchMock = vi.fn(async () =>
      response({ status: "completed", route_outcome: "approved", stages: [], warnings: [], errors: [] }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await simulateWorkflowVersion(selectors, "v1", {
      requester_user_id: "u1",
      as_of: "2026-12-20T10:00:00.000Z",
      transaction: { amount: "10.00" },
    });
    const [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/v1/workflow-versions/v1/simulate");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({
      requester_user_id: "u1",
      as_of: "2026-12-20T10:00:00.000Z",
      transaction: { amount: "10.00" },
    });
  });
});
