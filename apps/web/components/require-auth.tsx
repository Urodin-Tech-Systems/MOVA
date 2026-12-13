"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import type { ReactNode } from "react";

import { useSession } from "@/components/session-provider";

/**
 * Client route guard for authenticated routes.
 *
 * - loading: shows a loading state (no redirect flash).
 * - anonymous: redirects to /login.
 * - error: recoverable-failure panel with retry (no redirect).
 * - forbidden with no retained session: authorization-denial panel.
 * - authenticated: renders children (backend authorization still applies).
 */
export default function RequireAuth({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { status, errorKind, refresh } = useSession();

  useEffect(() => {
    if (status === "anonymous") {
      router.replace("/login");
    }
  }, [status, router]);

  if (status === "loading") {
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center px-6 py-16">
        <p role="status" className="text-sm text-slate-500 dark:text-slate-400">
          Checking your session…
        </p>
      </main>
    );
  }

  if (status === "anonymous") {
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center px-6 py-16">
        <p role="status" className="text-sm text-slate-500 dark:text-slate-400">
          Redirecting to sign in…
        </p>
      </main>
    );
  }

  if (status === "error") {
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center gap-4 px-6 py-16 text-center">
        {errorKind === "forbidden" ? (
          <>
            <h1 className="text-2xl font-semibold tracking-tight">Access denied</h1>
            <p className="text-sm text-slate-600 dark:text-slate-300">
              Your session is valid, but this context is not available to your
              account. This is an authorization denial, not a sign-in problem.
            </p>
          </>
        ) : (
          <>
            <h1 className="text-2xl font-semibold tracking-tight">Session unavailable</h1>
            <p className="text-sm text-slate-600 dark:text-slate-300">
              MOVA could not verify your session. Check your connection and try
              again — your sign-in has not been discarded.
            </p>
          </>
        )}
        <button
          type="button"
          onClick={() => void refresh()}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
        >
          Retry
        </button>
      </main>
    );
  }

  return <>{children}</>;
}
