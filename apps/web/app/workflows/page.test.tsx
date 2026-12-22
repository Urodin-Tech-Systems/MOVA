import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WorkflowsPage from "./page";
import { SessionProvider } from "@/components/session-provider";
import type { SessionState } from "@/lib/auth-client";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/workflows",
}));

const TENANT = "11111111-1111-4111-8111-111111111111";
const ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const DEF = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const VER = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
const OTHER_ORG = "dddddddd-dddd-4ddd-8ddd-dddddddddddd";

function session(permissions: string[]): SessionState {
  return {
    authenticated: true,
    user: { id: "user-1", email: "admin@mova.local", full_name: "Ada Admin" },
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

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

interface RecordedCall {
  path: string;
  url: string;
  method: string;
  headers: Record<string, string>;
  body: Record<string, unknown> | undefined;
}

function configuration(stageName = "Manager review") {
  return {
    schema_version: 1,
    stages: [
      {
        id: "manager_review",
        name: stageName,
        approval_groups: [
          {
            id: "manager_group",
            resolver: { type: "requester_manager" },
            quorum: { type: "any" },
          },
        ],
        on_reject: "reject",
      },
    ],
  };
}

function makeVersion(overrides: Record<string, unknown> = {}) {
  return {
    id: VER,
    definition_id: DEF,
    organization_id: ORG,
    sequence: 1,
    configuration: configuration(),
    schema_version: 1,
    status: "draft",
    version: 1,
    published_at: null,
    activated_at: null,
    retired_at: null,
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-20T10:00:00Z",
    ...overrides,
  };
}

interface MockState {
  definitions: Array<Record<string, unknown>>;
  version: Record<string, unknown>;
  versions: Array<Record<string, unknown>>;
  historyChanges: Array<Record<string, unknown>>;
  governance: Array<Record<string, unknown>>;
}

function initialState(overrides: Partial<MockState> = {}): MockState {
  const version = makeVersion();
  return {
    definitions: [
      {
        id: DEF,
        organization_id: ORG,
        code: "PURCHASE",
        domain: "procurement",
        transaction_type: "purchase",
        name: "Purchase approval",
        description: "Purchase requests",
        status: "active",
        version: 2,
        active_version: null,
        latest_version: null,
        created_at: "2026-12-20T10:00:00Z",
        updated_at: "2026-12-20T10:00:00Z",
      },
    ],
    version,
    versions: [version],
    historyChanges: [],
    governance: [],
    ...overrides,
  };
}

interface MockOptions {
  custom?: (call: RecordedCall) => Response | undefined;
}

function installFetch(permissions: string[], state: MockState = initialState(), options: MockOptions = {}) {
  const calls: RecordedCall[] = [];
  const mock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const raw = String(input);
    const parsed = new URL(raw, "http://localhost");
    let body: Record<string, unknown> | undefined;
    if (typeof init.body === "string") {
      try {
        body = JSON.parse(init.body) as Record<string, unknown>;
      } catch {
        body = undefined;
      }
    }
    const call: RecordedCall = {
      path: parsed.pathname,
      url: parsed.pathname + parsed.search,
      method: (init.method ?? "GET").toUpperCase(),
      headers: (init.headers as Record<string, string>) ?? {},
      body,
    };
    calls.push(call);
    const customResponse = options.custom?.(call);
    if (customResponse) return customResponse;

    const { pathname } = parsed;
    if (call.method === "GET" && pathname === "/api/v1/auth/session") {
      return jsonResponse(session(permissions));
    }
    if (pathname === "/api/v1/workflows") {
      if (call.method === "GET") return jsonResponse({ results: state.definitions });
      if (call.method === "POST") {
        const created = {
          id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
          organization_id: ORG,
          code: body?.code,
          domain: body?.domain,
          transaction_type: body?.transaction_type,
          name: body?.name,
          description: body?.description,
          status: "active",
          version: 1,
          active_version: null,
          latest_version: null,
          created_at: "2026-12-20T10:00:00Z",
          updated_at: "2026-12-20T10:00:00Z",
        };
        state.definitions = [...state.definitions, created];
        return jsonResponse(created, 201);
      }
    }
    if (pathname === `/api/v1/workflows/${DEF}/versions`) {
      if (call.method === "GET") return jsonResponse({ results: state.versions });
      if (call.method === "POST") {
        const created = makeVersion({ id: "ffffffff-ffff-4fff-8fff-ffffffffffff", sequence: 2 });
        state.versions = [...state.versions, created];
        state.version = created;
        return jsonResponse(created, 201);
      }
    }
    if (pathname === `/api/v1/workflow-versions/${VER}/history` && call.method === "GET") {
      return jsonResponse({ version: state.version, governance_changes: state.historyChanges });
    }
    if (pathname === `/api/v1/workflow-versions/${VER}` && call.method === "PATCH") {
      const updated = {
        ...state.version,
        configuration: body?.configuration,
        version: Number(state.version.version) + 1,
      };
      state.version = updated;
      state.versions = state.versions.map((v) => (v.id === VER ? updated : v));
      return jsonResponse(updated);
    }
    if (pathname === `/api/v1/workflow-versions/${VER}/validate` && call.method === "POST") {
      const updated = { ...state.version, version: Number(state.version.version) + 1, status: "validated" };
      state.version = updated;
      state.versions = state.versions.map((v) => (v.id === VER ? updated : v));
      return jsonResponse({ ...updated, validation: { valid: true, issues: [] } });
    }
    if (pathname === `/api/v1/workflow-versions/${VER}/simulate` && call.method === "POST") {
      return jsonResponse({
        status: "completed",
        route_outcome: "approved",
        stages: [],
        warnings: [],
        errors: [],
      });
    }
    if (
      (pathname === `/api/v1/workflow-versions/${VER}/publish` ||
        pathname === `/api/v1/workflow-versions/${VER}/activate`) &&
      call.method === "POST"
    ) {
      return jsonResponse({
        id: "99999999-9999-4999-8999-999999999999",
        change_type: pathname.endsWith("/publish") ? "workflow_publish" : "workflow_activate",
        target_type: "workflow_version",
        target_id: VER,
        organization_id: ORG,
        maker_id: "user-1",
        status: "pending",
        reason: body?.reason,
        expected_version: body?.expected_version,
        version: 1,
      });
    }
    if (pathname === `/api/v1/workflow-versions/${VER}/retire` && call.method === "POST") {
      const updated = { ...state.version, version: Number(state.version.version) + 1, status: "retired" };
      state.version = updated;
      state.versions = state.versions.map((v) => (v.id === VER ? updated : v));
      return jsonResponse(updated);
    }
    if (pathname === `/api/v1/workflow-versions/${VER}/withdraw` && call.method === "POST") {
      const updated = { ...state.version, version: Number(state.version.version) + 1, status: "retired" };
      state.version = updated;
      state.versions = state.versions.map((v) => (v.id === VER ? updated : v));
      return jsonResponse(updated);
    }
    if (pathname === "/api/v1/authorization/governance-changes" && call.method === "GET") {
      return jsonResponse({ results: state.governance });
    }
    if (
      pathname.startsWith("/api/v1/authorization/governance-changes/") &&
      call.method === "POST"
    ) {
      const [, , , , , , , id, action] = pathname.split("/");
      return jsonResponse({ id, status: action === "reject" ? "rejected" : action, version: 1 });
    }
    return jsonResponse(
      { error: { code: "not_found", message: `Unexpected request ${call.method} ${call.url}` } },
      404,
    );
  });
  vi.stubGlobal("fetch", mock);
  return { calls, state };
}

function renderPage() {
  return render(
    <SessionProvider>
      <WorkflowsPage />
    </SessionProvider>,
  );
}

async function waitForEditor() {
  expect((await screen.findAllByText("Purchase approval")).length).toBeGreaterThan(0);
  expect(await screen.findByText("Approval route editor")).toBeTruthy();
  await screen.findByLabelText("Stage name");
}

const MANAGE = ["workflow.definition.read", "workflow.definition.manage"];

describe("workflow definitions page", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=test-csrf";
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("does not load workflow data without read permission", async () => {
    const { calls } = installFetch([]);
    renderPage();
    expect(
      await screen.findByText(/does not have permission to read workflow definitions/i),
    ).toBeTruthy();
    expect(calls.some((c) => c.path.endsWith("/workflows"))).toBe(false);
    expect(calls.some((c) => c.path.includes("governance-changes"))).toBe(false);
  });

  it("shows organisation-scoped definitions and the structured draft editor", async () => {
    installFetch(MANAGE);
    renderPage();
    await waitForEditor();
    expect(screen.getByRole("button", { name: "Add stage" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Validate" }).length).toBe(1);
    expect(screen.getByRole("heading", { name: "Simulation" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "New definition" })).toBeTruthy();
  });

  it("keeps the editor strictly read-only without manage permission", async () => {
    const state = initialState({
      governance: [
        {
          id: "gggggggg-gggg-4ggg-8ggg-gggggggggggg",
          change_type: "workflow_publish",
          target_type: "workflow_version",
          target_id: VER,
          organization_id: ORG,
          maker_id: "maker-1",
          status: "pending",
          reason: "Publish v1",
          version: 1,
        },
      ],
    });
    const { calls } = installFetch(
      ["workflow.definition.read", "authorization.assignment.read"],
      state,
    );
    renderPage();
    await waitForEditor();
    expect(screen.queryByRole("button", { name: "Add stage" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Validate" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Save draft" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Run simulation" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New definition" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Simulation" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Safety actions" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Governance submission" })).toBeNull();
    expect((screen.getByLabelText("Stage ID") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Remove stage" }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    const queuePanel = (await screen.findByRole("heading", { name: "Workflow governance queue" }))
      .closest("section")!;
    expect(
      within(queuePanel).getByText(/requires workflow definition management permission/i),
    ).toBeTruthy();
    expect(within(queuePanel).queryByRole("button", { name: "Approve" })).toBeNull();
    expect(within(queuePanel).queryByRole("button", { name: "Reject" })).toBeNull();
    expect(within(queuePanel).queryByRole("button", { name: "Apply approved change" })).toBeNull();
    const queueCall = calls.find((c) => c.path === "/api/v1/authorization/governance-changes");
    expect(queueCall?.url).toBe(
      `/api/v1/authorization/governance-changes?organization_id=${ORG}&change_type=workflow_publish&change_type=workflow_activate`,
    );
  });

  it("creates a workflow definition with CSRF and selector headers", async () => {
    const { calls } = installFetch(MANAGE);
    renderPage();
    await waitForEditor();
    fireEvent.click(screen.getByRole("button", { name: "New definition" }));
    fireEvent.change(screen.getByLabelText("code"), { target: { value: "LEAVE" } });
    fireEvent.change(screen.getByLabelText("domain"), { target: { value: "hr" } });
    fireEvent.change(screen.getByLabelText("transaction type"), {
      target: { value: "leave_request" },
    });
    fireEvent.change(screen.getByLabelText("name"), { target: { value: "Leave approval" } });
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Annual leave requests" },
    });
    const submit = screen.getByRole("button", { name: "Create definition" });
    fireEvent.submit(submit.closest("form")!);
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.path === "/api/v1/workflows")).toBe(true),
    );
    const post = calls.find((c) => c.method === "POST" && c.path === "/api/v1/workflows")!;
    expect(post.headers["x-tenant-id"]).toBe(TENANT);
    expect(post.headers["x-organization-id"]).toBe(ORG);
    expect(post.headers["x-csrftoken"]).toBe("test-csrf");
    expect(post.headers["content-type"]).toBe("application/json");
    expect(post.body).toEqual({
      code: "LEAVE",
      domain: "hr",
      transaction_type: "leave_request",
      name: "Leave approval",
      description: "Annual leave requests",
    });
    expect(
      await screen.findByText("Workflow definition created with its first draft version."),
    ).toBeTruthy();
  });

  it("marks the editor dirty, gates validate/simulate and saves with the original base version", async () => {
    const { calls } = installFetch(MANAGE);
    renderPage();
    await waitForEditor();
    const nameInput = screen.getByLabelText("Stage name");
    fireEvent.change(nameInput, { target: { value: "Manager approval" } });
    expect(await screen.findByText(/Unsaved changes/)).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "Validate" }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(
      (screen.getByRole("button", { name: "Run simulation" }) as HTMLButtonElement).disabled,
    ).toBe(true);
    for (const button of screen.getAllByRole("button", { name: "Save draft" })) {
      expect((button as HTMLButtonElement).disabled).toBe(false);
    }
    fireEvent.click(screen.getAllByRole("button", { name: "Save draft" })[0]);
    await waitFor(() =>
      expect(
        calls.some(
          (c) => c.method === "PATCH" && c.path === `/api/v1/workflow-versions/${VER}`,
        ),
      ).toBe(true),
    );
    const patch = calls.find((c) => c.method === "PATCH")!;
    expect(patch.headers["x-csrftoken"]).toBe("test-csrf");
    expect(patch.headers["x-organization-id"]).toBe(ORG);
    expect(patch.headers["x-tenant-id"]).toBe(TENANT);
    expect(patch.body?.expected_version).toBe(1);
    expect(
      ((patch.body?.configuration as { stages: Array<{ name: string }> }).stages[0]).name,
    ).toBe("Manager approval");
    expect(await screen.findByText("Draft saved.")).toBeTruthy();
    expect(screen.queryByText(/Unsaved changes/)).toBeNull();
  });

  it("blocks saving while a guard field is invalid JSON and clears after a valid blur", async () => {
    installFetch(MANAGE);
    renderPage();
    await waitForEditor();
    const guard = screen.getByLabelText(/Stage guard/);
    fireEvent.change(guard, { target: { value: "{not json" } });
    fireEvent.blur(guard);
    expect(await screen.findByText("Enter a valid JSON object.")).toBeTruthy();
    for (const button of screen.getAllByRole("button", { name: "Save draft" })) {
      expect((button as HTMLButtonElement).disabled).toBe(true);
    }
    fireEvent.change(guard, {
      target: { value: '{"operand":"transaction.amount","operator":"gte","value":100}' },
    });
    fireEvent.blur(guard);
    await waitFor(() =>
      expect(screen.queryByText("Enter a valid JSON object.")).toBeNull(),
    );
    for (const button of screen.getAllByRole("button", { name: "Save draft" })) {
      expect((button as HTMLButtonElement).disabled).toBe(false);
    }
  });

  it("surfaces validation details from a 400 response", async () => {
    installFetch(MANAGE, initialState(), {
      custom: (call) =>
        call.method === "POST" && call.path === `/api/v1/workflow-versions/${VER}/validate`
          ? jsonResponse(
              {
                error: {
                  code: "invalid_configuration",
                  message: "Workflow configuration did not pass validation.",
                  details: [
                    {
                      code: "stage.missing_group",
                      path: "stages[0].approval_groups",
                      message: "At least one approval group is required.",
                    },
                  ],
                },
              },
              400,
            )
          : undefined,
    });
    renderPage();
    await waitForEditor();
    fireEvent.click(screen.getByRole("button", { name: "Validate" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("Workflow configuration did not pass validation.")).toBeTruthy();
    expect(await screen.findByText("Validation result")).toBeTruthy();
    expect(screen.getByText("stages[0].approval_groups")).toBeTruthy();
    expect(screen.getByText(/At least one approval group is required\./)).toBeTruthy();
    expect(screen.getByText(/stage\.missing_group/)).toBeTruthy();
  });

  it("validates successfully and displays the validation result", async () => {
    const { calls } = installFetch(MANAGE);
    renderPage();
    await waitForEditor();
    fireEvent.click(screen.getByRole("button", { name: "Validate" }));
    expect(await screen.findByText("Validation completed.")).toBeTruthy();
    expect(await screen.findByText("Configuration passed validation.")).toBeTruthy();
    const validateCall = calls.find((c) => c.path.endsWith("/validate"))!;
    expect(validateCall.body).toEqual({ expected_version: 1 });
    expect(validateCall.headers["x-csrftoken"]).toBe("test-csrf");
  });

  it("simulates without reloading definitions and renders the route outcome", async () => {
    const { calls } = installFetch(MANAGE);
    renderPage();
    await waitForEditor();
    const definitionFetchesBefore = calls.filter(
      (c) => c.method === "GET" && c.path === "/api/v1/workflows",
    ).length;
    fireEvent.change(screen.getByLabelText("Transaction amount"), {
      target: { value: "125.50" },
    });
    fireEvent.change(screen.getByLabelText("Transaction category"), {
      target: { value: "PURCHASE" },
    });
    fireEvent.change(screen.getByLabelText("Site code"), { target: { value: "SITE_MAIN" } });
    fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
    expect(
      await screen.findByText("Simulation completed. Review the route outcome and resolver results."),
    ).toBeTruthy();
    const sim = calls.find((c) => c.path.endsWith("/simulate"))!;
    expect(sim.headers["x-csrftoken"]).toBe("test-csrf");
    expect(sim.body).toMatchObject({
      requester_user_id: "user-1",
      transaction: { amount: "125.50", category: "PURCHASE", site: "SITE_MAIN" },
    });
    expect(typeof sim.body?.as_of).toBe("string");
    expect(screen.getByText("approved")).toBeTruthy();
    expect(
      calls.filter((c) => c.method === "GET" && c.path === "/api/v1/workflows").length,
    ).toBe(definitionFetchesBefore);
  });

  it("keeps the publication proposal disabled until a complete simulation and required fields exist", async () => {
    const state = initialState({ version: makeVersion({ status: "validated" }) });
    state.versions = [state.version];
    const { calls } = installFetch(MANAGE, state);
    renderPage();
    await waitForEditor();
    const submit = screen.getByRole("button", { name: "Submit publication proposal" });
    expect((submit as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
    await screen.findByText("Simulation completed. Review the route outcome and resolver results.");
    expect((submit as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(
      screen.getByPlaceholderText("Explain why this version should be published or activated."),
      { target: { value: "  Publish v1 for rollout  " } },
    );
    fireEvent.change(screen.getByLabelText("Effective date and time"), {
      target: { value: "2026-12-22T10:00" },
    });
    await waitFor(() => expect((submit as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(submit);
    expect(
      await screen.findByText("Publication proposal submitted for independent review."),
    ).toBeTruthy();
    const publish = calls.find((c) => c.path.endsWith("/publish"))!;
    expect(publish.method).toBe("POST");
    expect(publish.headers["x-csrftoken"]).toBe("test-csrf");
    expect(publish.body).toMatchObject({
      expected_version: 1,
      expected_definition_version: 2,
      effective_at: new Date("2026-12-22T10:00").toISOString(),
      reason: "Publish v1 for rollout",
      simulation: { requester_user_id: "user-1", transaction: {} },
    });
    expect(publish.body?.simulation).toMatchObject({ as_of: expect.any(String) });
  });

  it("blocks proposals after an incomplete simulation", async () => {
    const state = initialState({ version: makeVersion({ status: "validated" }) });
    state.versions = [state.version];
    installFetch(MANAGE, state, {
      custom: (call) =>
        call.path.endsWith("/simulate")
          ? jsonResponse({
              status: "completed",
              route_outcome: "incomplete",
              stages: [],
              warnings: [{ code: "missing_context" }],
              errors: [],
            })
          : undefined,
    });
    renderPage();
    await waitForEditor();
    fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
    expect(
      await screen.findByText(/The simulation route is incomplete/),
    ).toBeTruthy();
    fireEvent.change(
      screen.getByPlaceholderText("Explain why this version should be published or activated."),
      { target: { value: "Publish" } },
    );
    fireEvent.change(screen.getByLabelText("Effective date and time"), {
      target: { value: "2026-12-22T10:00" },
    });
    expect(
      (screen.getByRole("button", { name: "Submit publication proposal" }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
  });

  it("retires a validated version with its own reason field and endpoint", async () => {
    const state = initialState({ version: makeVersion({ status: "validated" }) });
    state.versions = [state.version];
    const { calls } = installFetch(MANAGE, state);
    renderPage();
    await waitForEditor();
    const reason = screen.getByPlaceholderText("Reason for retirement or withdrawal");
    const retire = screen.getByRole("button", { name: "Retire version" });
    expect((retire as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(reason, { target: { value: "  Superseded by v2  " } });
    await waitFor(() => expect((retire as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(retire);
    expect(await screen.findByText("Workflow version retired.")).toBeTruthy();
    const call = calls.find((c) => c.path.endsWith("/retire"))!;
    expect(call.method).toBe("POST");
    expect(call.headers["x-csrftoken"]).toBe("test-csrf");
    expect(call.body).toEqual({ expected_version: 1, reason: "Superseded by v2" });
  });

  it("withdraws an active version and hides the editor", async () => {
    const state = initialState({ version: makeVersion({ status: "active" }) });
    state.versions = [state.version];
    const { calls } = installFetch(MANAGE, state);
    renderPage();
    expect(await screen.findByText(/This version is immutable/)).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("Reason for retirement or withdrawal"), {
      target: { value: "Withdrawing for correction" },
    });
    const withdraw = screen.getByRole("button", { name: "Withdraw active version" });
    await waitFor(() => expect((withdraw as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(withdraw);
    expect(await screen.findByText("Active version withdrawn.")).toBeTruthy();
    const call = calls.find((c) => c.path.endsWith("/withdraw"))!;
    expect(call.body).toEqual({ expected_version: 1, reason: "Withdrawing for correction" });
  });

  it("hides simulation, safety actions and editor for retired versions", async () => {
    const state = initialState({ version: makeVersion({ status: "retired" }) });
    state.versions = [state.version];
    installFetch(MANAGE, state);
    renderPage();
    expect(await screen.findByText(/This version is immutable/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Simulation" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Safety actions" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Governance submission" })).toBeNull();
  });

  it("keeps local edits and reloads history after a 409 conflict", async () => {
    const { calls } = installFetch(MANAGE, initialState(), {
      custom: (call) =>
        call.method === "PATCH" && call.path === `/api/v1/workflow-versions/${VER}`
          ? jsonResponse(
              {
                error: {
                  code: "version_conflict",
                  message: "Workflow version has changed. Reload and try again.",
                },
              },
              409,
            )
          : undefined,
    });
    renderPage();
    await waitForEditor();
    const historyBefore = calls.filter((c) => c.path.endsWith("/history")).length;
    fireEvent.change(screen.getByLabelText("Stage name"), { target: { value: "Local edit" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save draft" })[0]);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("Workflow version has changed. Reload and try again.")).toBeTruthy();
    expect((screen.getByLabelText("Stage name") as HTMLInputElement).value).toBe("Local edit");
    await waitFor(() =>
      expect(calls.filter((c) => c.path.endsWith("/history")).length).toBeGreaterThan(historyBefore),
    );
    fireEvent.click(screen.getAllByRole("button", { name: "Save draft" })[0]);
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "PATCH").length).toBe(2),
    );
    expect(calls.filter((c) => c.method === "PATCH")[1].body?.expected_version).toBe(1);
  });

  it("reloads server configuration on explicit reload and clears dirty state", async () => {
    const state = initialState();
    state.version = makeVersion({ configuration: configuration("Server name"), version: 3 });
    state.versions = [state.version];
    const { calls } = installFetch(MANAGE, state);
    renderPage();
    await waitForEditor();
    fireEvent.change(screen.getByLabelText("Stage name"), { target: { value: "Local name" } });
    expect(await screen.findByText(/Unsaved changes/)).toBeTruthy();
    const historyBefore = calls.filter((c) => c.path.endsWith("/history")).length;
    fireEvent.click(screen.getByRole("button", { name: "Reload version" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.path.endsWith("/history")).length).toBeGreaterThan(historyBefore),
    );
    await waitFor(() =>
      expect((screen.getByLabelText("Stage name") as HTMLInputElement).value).toBe("Server name"),
    );
    expect(screen.queryByText(/Unsaved changes/)).toBeNull();
  });

  it("gates the governance queue actions by role and filters to the active organisation", async () => {
    const base = {
      target_type: "workflow_version",
      target_id: VER,
      organization_id: ORG,
      reason: "Proposal reason",
      version: 3,
    };
    const state = initialState({
      governance: [
        { ...base, id: "11111111-aaaa-4aaa-8aaa-aaaaaaaaaaaa", change_type: "workflow_publish", maker_id: "maker-1", status: "pending" },
        { ...base, id: "22222222-aaaa-4aaa-8aaa-aaaaaaaaaaaa", change_type: "workflow_activate", maker_id: "user-1", status: "pending" },
        { ...base, id: "33333333-aaaa-4aaa-8aaa-aaaaaaaaaaaa", change_type: "workflow_publish", maker_id: "maker-1", status: "approved" },
        { ...base, id: "44444444-aaaa-4aaa-8aaa-aaaaaaaaaaaa", change_type: "workflow_publish", maker_id: "maker-1", status: "pending", organization_id: OTHER_ORG },
        { ...base, id: "55555555-aaaa-4aaa-8aaa-aaaaaaaaaaaa", change_type: "delegation_grant", maker_id: "maker-1", status: "pending" },
      ],
    });
    const { calls } = installFetch(
      [...MANAGE, "authorization.assignment.read"],
      state,
    );
    renderPage();
    await waitForEditor();
    const panel = (await screen.findByRole("heading", { name: "Workflow governance queue" }))
      .closest("section")!;
    await waitFor(() => expect(within(panel).getByText("2 pending")).toBeTruthy());
    expect(within(panel).getByText("Approve")).toBeTruthy();
    expect(within(panel).getByText("Reject")).toBeTruthy();
    expect(within(panel).getByText("Cancel proposal")).toBeTruthy();
    expect(within(panel).getByText("Apply approved change")).toBeTruthy();
    expect(within(panel).queryByText("delegation grant · workflow_version")).toBeNull();
    expect(within(panel).getAllByText(/workflow publish/).length).toBe(2);
    const fetches = calls.filter((c) => c.path === "/api/v1/authorization/governance-changes");
    const params = new URLSearchParams(fetches[fetches.length - 1].url.split("?")[1]);
    expect(params.get("organization_id")).toBe(ORG);
    expect(params.getAll("change_type")).toEqual(["workflow_publish", "workflow_activate"]);

    fireEvent.click(within(panel).getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Proposal approved.")).toBeTruthy();
    const approve = calls.find(
      (c) =>
        c.method === "POST" &&
        c.path === "/api/v1/authorization/governance-changes/11111111-aaaa-4aaa-8aaa-aaaaaaaaaaaa/approve",
    )!;
    expect(approve.body).toEqual({ expected_version: 3 });
    expect(approve.headers["x-csrftoken"]).toBe("test-csrf");

    fireEvent.click(within(panel).getByRole("button", { name: "Apply approved change" }));
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.method === "POST" &&
            c.path === "/api/v1/authorization/governance-changes/33333333-aaaa-4aaa-8aaa-aaaaaaaaaaaa/apply",
        ),
      ).toBe(true),
    );
  });

  it("does not fetch or render the governance queue without assignment read permission", async () => {
    const state = initialState({
      governance: [
        {
          id: "11111111-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
          change_type: "workflow_publish",
          target_type: "workflow_version",
          target_id: VER,
          organization_id: ORG,
          maker_id: "maker-1",
          status: "pending",
          reason: "Publish",
          version: 1,
        },
      ],
    });
    const { calls } = installFetch(MANAGE, state);
    renderPage();
    await waitForEditor();
    expect(screen.queryByRole("heading", { name: "Workflow governance queue" })).toBeNull();
    expect(calls.some((c) => c.path.includes("governance-changes"))).toBe(false);
  });

  it("generates unique stage and group identifiers and manages group_quorum", async () => {
    installFetch(MANAGE);
    renderPage();
    await waitForEditor();
    fireEvent.click(screen.getByRole("button", { name: "Add stage" }));
    const stageIds = screen.getAllByLabelText("Stage ID") as HTMLInputElement[];
    expect(stageIds.length).toBe(2);
    expect(stageIds[0].value).not.toBe(stageIds[1].value);
    expect(stageIds.every((input) => input.value.length > 0)).toBe(true);

    const addGroups = screen.getAllByRole("button", { name: "Add group" });
    fireEvent.click(addGroups[0]);
    const groupIds = screen.getAllByLabelText("Group ID") as HTMLInputElement[];
    expect(new Set(groupIds.map((input) => input.value)).size).toBe(groupIds.length);
    expect(await screen.findByText("Stage quorum across approval groups")).toBeTruthy();
    const groupQuorum = screen.getByLabelText("Group quorum") as HTMLSelectElement;
    fireEvent.change(groupQuorum, { target: { value: "count" } });
    const requiredGroups = (await screen.findByLabelText("Required groups")) as HTMLInputElement;
    expect(requiredGroups.value).toBe("1");

    fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]);
    await waitFor(() => expect(screen.queryByText("Stage quorum across approval groups")).toBeNull());

    fireEvent.change(screen.getAllByLabelText("Quorum")[0], { target: { value: "count" } });
    const requiredApprovals = (await screen.findByLabelText("Required approvals")) as HTMLInputElement;
    expect(requiredApprovals.max).toBe("1");
    fireEvent.change(requiredApprovals, { target: { value: "1" } });
    expect(requiredApprovals.value).toBe("1");
  });

  it("renders field-level error details instead of raw JSON when applicable", async () => {
    installFetch(MANAGE, initialState(), {
      custom: (call) =>
        call.path.endsWith("/simulate")
          ? jsonResponse(
              {
                error: {
                  code: "validation_error",
                  message: "Simulation input is invalid.",
                  details: { amount: ["A decimal amount is required."] },
                },
              },
              400,
            )
          : undefined,
    });
    renderPage();
    await waitForEditor();
    fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("Simulation input is invalid.")).toBeTruthy();
    expect(within(alert).getByText("amount")).toBeTruthy();
    expect(within(alert).getByText(/A decimal amount is required\./)).toBeTruthy();
    expect(alert.querySelector("pre")).toBeNull();
  });
});
