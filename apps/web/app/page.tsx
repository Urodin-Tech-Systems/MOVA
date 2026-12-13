"use client";

import { useEffect, useState } from "react";

import AppShell from "@/components/app-shell";
import RequireAuth from "@/components/require-auth";
import { useSession } from "@/components/session-provider";
import { fetchApiHealth } from "@/lib/api";

/**
 * Authenticated dashboard (Slice B). Replaces the Foundation 0.1 placeholder:
 * no upstream API URL is rendered, and all context comes from the
 * server-verified session payload.
 */
export default function HomePage() {
  return (
    <RequireAuth>
      <AppShell>
        <Dashboard />
      </AppShell>
    </RequireAuth>
  );
}

function Dashboard() {
  const { session, contextEpoch } = useSession();
  const [apiStatus, setApiStatus] = useState<"online" | "unreachable">("unreachable");

  useEffect(() => {
    let cancelled = false;
    void fetchApiHealth().then((value) => {
      if (!cancelled) setApiStatus(value);
    });
    return () => {
      cancelled = true;
    };
  }, [contextEpoch]);

  if (!session?.authenticated) {
    return null;
  }

  const tenant = session.active_tenant;
  const organization = session.active_organization;
  const permissions = session.permissions ?? [];
  const firstName = session.user?.full_name?.split(" ")[0] ?? "there";

  return (
    <div className="space-y-8">
      <header className="space-y-2">
        <p className="text-sm font-semibold uppercase tracking-[0.2em] text-slate-500 dark:text-slate-400">
          Urodin Tech Systems
        </p>
        <h1 className="text-3xl font-semibold tracking-tight">
          Welcome back, {firstName}
        </h1>
        <p className="max-w-xl text-slate-600 dark:text-slate-300">
          You are signed in to MOVA with a server-verified session. Your
          tenant and organization context below comes from your active
          memberships.
        </p>
      </header>

      <section className="grid gap-4 sm:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Active context
          </h2>
          <p className="mt-2 text-lg font-medium">
            {tenant ? tenant.name : "No tenant selected"}
          </p>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            {organization
              ? `${organization.name} (${organization.code})`
              : "No organization selected"}
          </p>
          {session.context_error ? (
            <p role="alert" className="mt-2 text-sm text-rose-600 dark:text-rose-400">
              Context could not be verified for this selection.
            </p>
          ) : null}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            API
          </h2>
          <p className="mt-2 flex items-center gap-2 text-lg font-medium">
            <span
              className={`inline-block h-2.5 w-2.5 rounded-full ${
                apiStatus === "online" ? "bg-emerald-500" : "bg-rose-500"
              }`}
              aria-hidden="true"
            />
            {apiStatus === "online" ? "Online" : "Unreachable"}
          </p>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Same-origin API connection via the web server.
          </p>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
          Your permissions in this context ({permissions.length})
        </h2>
        {permissions.length === 0 ? (
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
            No permissions are granted for the active context yet.
          </p>
        ) : (
          <ul className="mt-3 flex flex-wrap gap-2">
            {permissions.map((permission) => (
              <li
                key={permission}
                className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200"
              >
                {permission}
              </li>
            ))}
          </ul>
        )}
      </section>

      <footer className="text-sm text-slate-500 dark:text-slate-400">
        Internal product. Do not use real client or patient data in development.
      </footer>
    </div>
  );
}
