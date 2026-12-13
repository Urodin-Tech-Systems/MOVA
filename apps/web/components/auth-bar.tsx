"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { useSession } from "@/components/session-provider";

export default function AuthBar() {
  const router = useRouter();
  const { status, session, errorKind, logout } = useSession();

  if (status === "loading") {
    return (
      <p role="status" className="text-sm text-slate-500 dark:text-slate-400">
        Checking session…
      </p>
    );
  }

  if (status === "anonymous" || !session?.authenticated) {
    return (
      <Link
        href="/login"
        className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
      >
        Sign in
      </Link>
    );
  }

  async function onLogout() {
    await logout();
    router.replace("/login");
    router.refresh();
  }

  return (
    <div className="flex items-center gap-4">
      <div className="text-right">
        <p className="text-sm font-medium text-slate-700 dark:text-slate-200">
          {session.user?.full_name ?? session.user?.email}
        </p>
        <p className="text-xs text-slate-500 dark:text-slate-400">{session.user?.email}</p>
        {errorKind ? (
          <p role="alert" className="text-xs text-rose-600 dark:text-rose-400">
            {errorKind === "forbidden"
              ? "Access denied for the selected context."
              : "Session action failed — please retry."}
          </p>
        ) : null}
      </div>
      <button
        type="button"
        onClick={() => void onLogout()}
        className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium dark:border-slate-700"
      >
        Sign out
      </button>
    </div>
  );
}
