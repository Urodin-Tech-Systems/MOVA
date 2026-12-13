// Organization profile client (Slice C). Same-origin only via the Next.js
// proxy; selectors always come from the server-verified session payload,
// never from user-typed identifiers. Types mirror
// OrganizationProfileSchema in the Django API.
import {
  SessionRequestError,
  apiFetch,
  selectorHeaders,
  withCsrf,
} from "@/lib/auth-client";
import type { ContextSelectors } from "@/lib/auth-client";

export interface OrganizationProfile {
  id: string;
  name: string;
  code: string;
  status: string;
  organization_type: string | null;
  registration_number: string | null;
  email: string | null;
  phone: string | null;
  address_line1: string | null;
  address_line2: string | null;
  city: string | null;
  region: string | null;
  postal_code: string | null;
  country: string | null;
  timezone: string | null;
  base_currency: string | null;
  fiscal_year_start_month: number | null;
  locale: string | null;
}

export type OrganizationProfileUpdate = Partial<
  Omit<OrganizationProfile, "id" | "code" | "status">
>;

export class OrganizationProfileRequestError extends Error {
  readonly status?: number;
  readonly fieldErrors: Record<string, string>;

  constructor(message: string, status?: number, fieldErrors: Record<string, string> = {}) {
    super(message);
    this.name = "OrganizationProfileRequestError";
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

type ErrorPayload = {
  error?: {
    message?: string;
    details?: Record<string, string[] | string> | string[];
  };
};

function flattenFieldErrors(
  details: unknown,
): Record<string, string> {
  if (!details || Array.isArray(details) || typeof details !== "object") return {};
  const flattened: Record<string, string> = {};
  for (const [field, messages] of Object.entries(details)) {
    if (Array.isArray(messages) && messages.length > 0) {
      flattened[field] = String(messages[0]);
    } else if (typeof messages === "string") {
      flattened[field] = messages;
    }
  }
  return flattened;
}

async function toError(response: Response): Promise<OrganizationProfileRequestError> {
  const payload = (await response.json().catch(() => ({}))) as ErrorPayload;
  const message =
    payload.error?.message ??
    (response.status === 403
      ? "You do not have permission to access the organization profile."
      : response.status === 401
        ? "Your session has expired. Sign in again."
        : "Could not load the organization profile.");
  return new OrganizationProfileRequestError(
    message,
    response.status,
    flattenFieldErrors(payload.error?.details),
  );
}

export async function fetchOrganizationProfile(
  selectors?: ContextSelectors,
): Promise<OrganizationProfile> {
  let response: Response;
  try {
    response = await apiFetch("/api/v1/organization/profile", {
      headers: selectorHeaders(selectors),
      cache: "no-store",
    });
  } catch (err) {
    if (err instanceof SessionRequestError) {
      throw new OrganizationProfileRequestError(err.message, err.status);
    }
    throw err;
  }
  if (!response.ok) throw await toError(response);
  return (await response.json()) as OrganizationProfile;
}

export async function updateOrganizationProfile(
  selectors: ContextSelectors | undefined,
  update: OrganizationProfileUpdate,
): Promise<OrganizationProfile> {
  let response: Response;
  try {
    response = await apiFetch(
      "/api/v1/organization/profile",
      await withCsrf({
        method: "PATCH",
        headers: selectorHeaders(selectors),
        body: JSON.stringify(update),
      }),
    );
  } catch (err) {
    if (err instanceof SessionRequestError) {
      throw new OrganizationProfileRequestError(err.message, err.status);
    }
    throw err;
  }
  if (!response.ok) throw await toError(response);
  return (await response.json()) as OrganizationProfile;
}
