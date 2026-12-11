"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { fetchSession, logout } from "@/lib/auth-client";
import type { SessionState } from "@/lib/auth-client";

export default function AuthBar() {
  const router = useRouter();
  const [session, setSession] = useState<SessionState | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchSession()
      .then((state) => {
        if (!cancelled) setSession(state);
      })
      .catch(() => {
        if (!cancelled) setError("Session unavailable");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function onLogout() {
    setError(null);
    try {
      await logout();
      setSession({ authenticated: false });
      router.replace("/login");
      router.refresh();
    } catch {
      setError("Logout failed");
    }
  }

  if (error) {
    return <p className="text-sm text-rose-600 dark:text-rose-400">{error}</p>;
  }
  if (session === null) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">Checking session…</p>;
  }
  if (!session.authenticated) {
    return (
      <Link
        href="/login"
        className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
      >
        Sign in
      </Link>
    );
  }
  return (
    <div className="flex items-center gap-4">
      <p className="text-sm text-slate-600 dark:text-slate-400">
        {session.user?.email}
        {session.active_tenant ? ` · ${session.active_tenant.name}` : ""}
      </p>
      <button
        type="button"
        onClick={onLogout}
        className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium dark:border-slate-700"
      >
        Sign out
      </button>
    </div>
  );
}
