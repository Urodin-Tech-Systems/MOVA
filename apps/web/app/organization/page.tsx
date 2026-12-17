"use client";

import { useEffect, useState } from "react";

import AppShell from "@/components/app-shell";
import RequireAuth from "@/components/require-auth";
import { useSession } from "@/components/session-provider";
import type { ContextSelectors } from "@/lib/auth-client";
import {
  OrganizationProfileRequestError,
  fetchOrganizationProfile,
  updateOrganizationProfile,
} from "@/lib/organization-profile";
import type { OrganizationProfile } from "@/lib/organization-profile";

const ORGANIZATION_TYPES: Array<[string, string]> = [
  ["company", "Company"],
  ["government_public_sector", "Government / public sector"],
  ["nonprofit", "Non-profit organization"],
  ["educational_institution", "Educational institution"],
  ["healthcare_organization", "Healthcare organization"],
  ["religious_organization", "Religious organization"],
  ["cooperative", "Cooperative"],
  ["partnership", "Partnership"],
  ["sole_proprietorship", "Sole proprietorship"],
  ["other", "Other"],
];

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

type FormValues = Record<string, string>;

const TEXT_FIELDS = [
  "name", "registration_number", "email", "phone",
  "address_line1", "address_line2", "city", "region", "postal_code",
  "country", "timezone", "base_currency", "locale",
] as const;

function toFormValues(profile: OrganizationProfile): FormValues {
  const values: FormValues = { organization_type: profile.organization_type ?? "" };
  for (const field of TEXT_FIELDS) {
    values[field] = String(profile[field] ?? "");
  }
  values.fiscal_year_start_month =
    profile.fiscal_year_start_month == null ? "" : String(profile.fiscal_year_start_month);
  return values;
}

function isUnconfigured(profile: OrganizationProfile | null): boolean {
  if (!profile) return true;
  return (
    profile.organization_type == null &&
    profile.registration_number == null &&
    profile.email == null &&
    profile.phone == null &&
    profile.address_line1 == null &&
    profile.address_line2 == null &&
    profile.city == null &&
    profile.region == null &&
    profile.postal_code == null &&
    profile.country == null &&
    profile.timezone == null &&
    profile.base_currency == null &&
    profile.fiscal_year_start_month == null &&
    profile.locale == null
  );
}

const inputClass =
  "mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";
const labelClass = "block text-sm font-medium";
const hintClass = "mt-1 text-xs text-slate-500 dark:text-slate-400";

export default function OrganizationPage() {
  return (
    <RequireAuth>
      <AppShell>
        <OrganizationProfilePage />
      </AppShell>
    </RequireAuth>
  );
}

function OrganizationProfilePage() {
  const { session, selectors, contextEpoch, refresh } = useSession();
  const permissions = new Set(session?.permissions ?? []);
  const canRead = permissions.has("organization.read");
  const canUpdate = permissions.has("organization.update");

  const selectorsForRequest: ContextSelectors = {
    tenantId: selectors.tenantId ?? session?.active_tenant?.id ?? undefined,
    organizationId:
      selectors.organizationId ?? session?.active_organization?.id ?? undefined,
  };
  const activeOrganizationId = session?.active_organization?.id ?? null;

  const [profile, setProfile] = useState<OrganizationProfile | null>(null);
  const [values, setValues] = useState<FormValues>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [savedMessage, setSavedMessage] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const tenantSelector = selectors.tenantId ?? session?.active_tenant?.id ?? undefined;
  const organizationSelector =
    selectors.organizationId ?? session?.active_organization?.id ?? undefined;

  useEffect(() => {
    // The shell keys content by contextEpoch, so a context change remounts
    // this page with fresh state; no stale organization data can render.
    if (!canRead) return;
    let cancelled = false;
    fetchOrganizationProfile({
      tenantId: tenantSelector,
      organizationId: organizationSelector,
    })
      .then((fetched) => {
        if (cancelled) return;
        setLoadError(null);
        setSavedMessage(null);
        setFieldErrors({});
        setProfile(fetched);
        setValues(toFormValues(fetched));
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setProfile(null);
        setValues({});
        if (err instanceof OrganizationProfileRequestError && err.status === 401) {
          void refresh();
          setLoadError("Your session has expired. Sign in again.");
        } else if (err instanceof OrganizationProfileRequestError) {
          setLoadError(err.message);
        } else {
          setLoadError("Could not load the organization profile.");
        }
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [contextEpoch, activeOrganizationId, tenantSelector, organizationSelector, reloadKey, canRead, refresh]);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    setFieldErrors({});
    setSavedMessage(null);
    const update: Record<string, string | number | null> = {};
    for (const field of TEXT_FIELDS) {
      update[field] = values[field] ?? "";
    }
    update.organization_type = values.organization_type || null;
    update.fiscal_year_start_month = values.fiscal_year_start_month
      ? Number(values.fiscal_year_start_month)
      : null;
    try {
      const updated = await updateOrganizationProfile(
        selectorsForRequest,
        update as never,
      );
      setProfile(updated);
      setValues(toFormValues(updated));
      setSavedMessage("Organization profile saved.");
    } catch (err) {
      if (err instanceof OrganizationProfileRequestError && err.status === 401) {
        void refresh();
        setSaveError("Your session has expired. Sign in again.");
      } else if (err instanceof OrganizationProfileRequestError) {
        setFieldErrors(err.fieldErrors);
        setSaveError(
          err.status === 403
            ? "You do not have permission to update this organization profile."
            : err.message,
        );
      } else {
        setSaveError("Could not save the organization profile. Try again.");
      }
    } finally {
      setSaving(false);
    }
  }

  function field(label: string, name: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) {
    return (
      <label className={labelClass} key={name}>
        {label}
        <input
          name={name}
          value={values[name] ?? ""}
          onChange={(event) =>
            setValues((current) => ({ ...current, [name]: event.target.value }))
          }
          disabled={!canUpdate || saving}
          aria-invalid={fieldErrors[name] ? true : undefined}
          aria-describedby={fieldErrors[name] ? `${name}-error` : undefined}
          className={inputClass}
          {...props}
        />
        {fieldErrors[name] ? (
          <span role="alert" id={`${name}-error`} className="mt-1 block text-xs text-rose-600 dark:text-rose-400">
            {fieldErrors[name]}
          </span>
        ) : null}
      </label>
    );
  }

  if (!canRead) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h1 className="text-xl font-semibold tracking-tight">Organization profile</h1>
        <p role="alert" className="mt-2 text-sm text-slate-600 dark:text-slate-300">
          You do not have permission to view the organization profile in this
          context. The backend enforces this independently of this page.
        </p>
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Organization profile</h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-600 dark:text-slate-300">
          Identity, contact, address and regional settings for the active
          organization. Organization code and status are platform-controlled.
        </p>
      </header>

      {loading ? (
        <p role="status" className="rounded-xl border border-slate-200 bg-white p-6 text-sm dark:border-slate-800 dark:bg-slate-900">
          Loading organization profile…
        </p>
      ) : loadError ? (
        <section role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-6 dark:border-rose-900 dark:bg-rose-950">
          <h2 className="font-semibold text-rose-800 dark:text-rose-200">Could not load the organization profile</h2>
          <p className="mt-1 text-sm text-rose-700 dark:text-rose-300">{loadError}</p>
          <button
            type="button"
            onClick={() => {
              setLoading(true);
              setLoadError(null);
              setReloadKey((key) => key + 1);
            }}
            className="mt-4 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
          >
            Retry
          </button>
        </section>
      ) : (
        <form onSubmit={onSubmit} className="space-y-6">
          {isUnconfigured(profile) ? (
            <p className="rounded-xl border border-slate-200 bg-white p-4 text-sm dark:border-slate-800 dark:bg-slate-900">
              No profile details are configured yet. Add the details below
              when you are ready.
            </p>
          ) : null}
          {!canUpdate ? (
            <p className="rounded-xl border border-slate-200 bg-white p-4 text-sm dark:border-slate-800 dark:bg-slate-900">
              You can view this profile but do not have permission to edit it.
            </p>
          ) : null}
          {saveError ? (
            <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-300">
              {saveError}
            </p>
          ) : null}
          {savedMessage ? (
            <p role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
              {savedMessage}
            </p>
          ) : null}

          <fieldset disabled={!canUpdate} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <legend className="px-1 font-semibold">Organization identity</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              {field("Organization name", "name")}
              <label className={labelClass}>
                Organization type
                <select
                  name="organization_type"
                  value={values.organization_type ?? ""}
                  onChange={(event) => setValues((c) => ({ ...c, organization_type: event.target.value }))}
                  disabled={!canUpdate || saving}
                  className={inputClass}
                >
                  <option value="">Not configured</option>
                  {ORGANIZATION_TYPES.map(([code, label]) => (
                    <option key={code} value={code}>{label}</option>
                  ))}
                </select>
                {fieldErrors.organization_type ? (
                  <span role="alert" className="mt-1 block text-xs text-rose-600 dark:text-rose-400">{fieldErrors.organization_type}</span>
                ) : null}
              </label>
              {field("Registration number", "registration_number")}
              <label className={labelClass}>
                Organization code
                <input value={profile?.code ?? ""} readOnly disabled className={inputClass} />
              </label>
              <label className={labelClass}>
                Status
                <input value={profile?.status ?? ""} readOnly disabled className={inputClass} />
              </label>
            </div>
          </fieldset>

          <fieldset disabled={!canUpdate} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <legend className="px-1 font-semibold">Contact information</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              {field("Email", "email", { type: "email", placeholder: "organization@example.org" })}
              {field("Phone", "phone", { type: "tel", placeholder: "+265 ..." })}
            </div>
          </fieldset>

          <fieldset disabled={!canUpdate} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <legend className="px-1 font-semibold">Physical address</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              {field("Address line 1", "address_line1")}
              {field("Address line 2", "address_line2")}
              {field("City", "city")}
              {field("Region / province / state", "region")}
              {field("Postal code", "postal_code")}
              <div>
                {field("Country (ISO alpha-2)", "country", { placeholder: "MW", maxLength: 2 })}
                <p className={hintClass}>Two-letter country code, for example MW.</p>
              </div>
            </div>
          </fieldset>

          <fieldset disabled={!canUpdate} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <legend className="px-1 font-semibold">Regional and localization settings</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                {field("Timezone (IANA)", "timezone", { placeholder: "Africa/Blantyre" })}
                <p className={hintClass}>For example Africa/Blantyre or Europe/London.</p>
              </div>
              {field("Locale", "locale", { placeholder: "en" })}
            </div>
          </fieldset>

          <fieldset disabled={!canUpdate} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <legend className="px-1 font-semibold">Financial configuration</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                {field("Base currency (ISO 4217)", "base_currency", { placeholder: "MWK", maxLength: 3 })}
                <p className={hintClass}>Three-letter currency code, for example MWK.</p>
              </div>
              <label className={labelClass}>
                Fiscal year start month
                <select
                  name="fiscal_year_start_month"
                  value={values.fiscal_year_start_month ?? ""}
                  onChange={(event) => setValues((c) => ({ ...c, fiscal_year_start_month: event.target.value }))}
                  disabled={!canUpdate || saving}
                  className={inputClass}
                >
                  <option value="">Not configured</option>
                  {MONTHS.map((month, index) => (
                    <option key={month} value={index + 1}>{month}</option>
                  ))}
                </select>
                {fieldErrors.fiscal_year_start_month ? (
                  <span role="alert" className="mt-1 block text-xs text-rose-600 dark:text-rose-400">{fieldErrors.fiscal_year_start_month}</span>
                ) : null}
              </label>
            </div>
          </fieldset>

          {canUpdate ? (
            <button
              type="submit"
              disabled={saving}
              className="rounded-md bg-slate-900 px-5 py-2.5 text-sm font-medium text-white disabled:opacity-60 dark:bg-slate-100 dark:text-slate-900"
            >
              {saving ? "Saving…" : "Save profile"}
            </button>
          ) : null}
        </form>
      )}
    </div>
  );
}
