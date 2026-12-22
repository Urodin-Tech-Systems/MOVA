"use client";

import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";

import AuthBar from "@/components/auth-bar";
import { useSession } from "@/components/session-provider";

interface NavItem {
  label: string;
  href?: string;
  /** Permission required for presentation; null means any authenticated user. */
  permission: string | null;
  planned?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { label: "Dashboard", href: "/", permission: null },
  { label: "Sites", permission: "organization.site.read", planned: true },
  { label: "Organization", href: "/organization", permission: "organization.read" },
  {
    label: "Structure",
    href: "/organization/structure",
    permission: "organization.structure.read",
  },
  { label: "Roles & assignments", href: "/authorization/roles", permission: "authorization.role.read" },
  { label: "Delegations", href: "/authorization/delegations", permission: "authorization.delegation.read" },
  { label: "Workflows", href: "/workflows", permission: "workflow.definition.read" },
  { label: "Audit", permission: "audit.read", planned: true },
];

/**
 * Authenticated application shell: header with user/sign-out, server-supplied
 * tenant and organization selectors, and permission-aware navigation.
 *
 * Permission gating here is presentation only — the backend API remains the
 * authorization authority for every request.
 */
export default function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const {
    status,
    session,
    selectors,
    contextEpoch,
    isSwitching,
    errorKind,
    selectContext,
    refresh,
    logout,
  } = useSession();

  if (status !== "authenticated" || !session?.authenticated) {
    return null;
  }

  const availableTenants = session.available_tenants ?? [];
  const selectedTenantId =
    selectors.tenantId ?? session.active_tenant?.id ?? availableTenants[0]?.id ?? "";
  const selectedTenant = availableTenants.find((t) => t.id === selectedTenantId) ?? null;
  const organizations = selectedTenant?.organizations ?? [];
  const selectedOrganizationId =
    selectors.organizationId ?? session.active_organization?.id ?? "";
  const granted = new Set([
    ...(session.permissions ?? []),
    ...(session.platform_permissions ?? []),
  ]);
  const visibleNav = NAV_ITEMS.filter(
    (item) => item.permission === null || granted.has(item.permission),
  );
  const needsOrganizationSelection =
    organizations.length > 1 && !session.active_organization && !isSwitching;

  async function onSignOut() {
    await logout();
    router.replace("/login");
    router.refresh();
  }

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950">
      <header className="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 px-6 py-3">
          <p className="text-lg font-semibold tracking-tight">MOVA</p>
          <nav aria-label="Primary" className="flex flex-wrap items-center gap-2">
            {visibleNav.map((item) =>
              item.href && !item.planned ? (
                <a
                  key={item.label}
                  href={item.href}
                  aria-current={pathname === item.href ? "page" : undefined}
                  className={
                    pathname === item.href
                      ? "rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
                      : "rounded-md px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
                  }
                >
                  {item.label}
                </a>
              ) : (
                <span
                  key={item.label}
                  aria-disabled="true"
                  title="Planned in a later increment"
                  className="rounded-md px-3 py-1.5 text-sm text-slate-400 dark:text-slate-500"
                >
                  {item.label}
                  <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-xs dark:bg-slate-800">
                    Planned
                  </span>
                </span>
              ),
            )}
          </nav>
          <div className="ml-auto flex items-center gap-4">
            <AuthBar />
          </div>
        </div>
        <div className="mx-auto flex max-w-6xl flex-wrap items-end gap-4 px-6 pb-3">
          <label className="text-sm">
            <span className="block text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Tenant
            </span>
            <select
              aria-label="Tenant"
              value={selectedTenantId}
              disabled={availableTenants.length === 0 || isSwitching}
              onChange={(event) => {
                const tenantId = event.target.value;
                const tenant = availableTenants.find((t) => t.id === tenantId);
                void selectContext({
                  tenantId,
                  organizationId: tenant?.organizations[0]?.id ?? null,
                });
              }}
              className="mt-1 rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              {availableTenants.length === 0 ? (
                <option value="">No tenant available</option>
              ) : (
                availableTenants.map((tenant) => (
                  <option key={tenant.id} value={tenant.id}>
                    {tenant.name}
                  </option>
                ))
              )}
            </select>
          </label>
          <label className="text-sm">
            <span className="block text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Organization
            </span>
            <select
              aria-label="Organization"
              value={selectedOrganizationId}
              disabled={organizations.length === 0 || isSwitching}
              onChange={(event) =>
                void selectContext({
                  tenantId: selectedTenantId || null,
                  organizationId: event.target.value || null,
                })
              }
              className="mt-1 rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              {organizations.length === 0 ? (
                <option value="">No organization available</option>
              ) : (
                organizations.map((org) => (
                  <option key={org.id} value={org.id}>
                    {org.name}
                  </option>
                ))
              )}
            </select>
          </label>
          {isSwitching ? (
            <p role="status" className="text-sm text-slate-500 dark:text-slate-400">
              Switching context…
            </p>
          ) : null}
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-8">
        {errorKind === "forbidden" ? (
          <div
            role="alert"
            className="mb-6 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-300"
          >
            Access denied for the selected tenant or organization. Your session
            remains valid — choose a context available to your account.
          </div>
        ) : errorKind ? (
          <div
            role="alert"
            className="mb-6 flex items-center gap-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200"
          >
            <p>Session data may be stale. Re-check your connection.</p>
            <button
              type="button"
              onClick={() => void refresh()}
              className="rounded-md border border-amber-300 px-3 py-1.5 text-sm font-medium dark:border-amber-700"
            >
              Retry
            </button>
          </div>
        ) : null}

        {availableTenants.length === 0 ? (
          <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h1 className="text-xl font-semibold tracking-tight">No access yet</h1>
            <p className="mt-2 max-w-xl text-sm text-slate-600 dark:text-slate-300">
              Your account is signed in, but no active tenant membership is
              available. Contact your administrator to be added to a tenant.
            </p>
            <button
              type="button"
              onClick={() => void onSignOut()}
              className="mt-4 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
            >
              Sign out
            </button>
          </section>
        ) : needsOrganizationSelection ? (
          <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h1 className="text-xl font-semibold tracking-tight">
              Select an organization
            </h1>
            <p className="mt-2 max-w-xl text-sm text-slate-600 dark:text-slate-300">
              You belong to several organizations in this tenant. Choose one
              above to continue.
            </p>
            {/* Downstream content stays hidden until a context is revalidated. */}
          </section>
        ) : (
          <div key={contextEpoch}>{children}</div>
        )}
      </main>
    </div>
  );
}
