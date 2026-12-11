import { fetchApiHealth, getApiBaseUrl } from "@/lib/api";
import AuthBar from "@/components/auth-bar";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const apiStatus = await fetchApiHealth();
  const online = apiStatus === "online";

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center gap-10 px-6 py-16">
      <header className="space-y-4">
        <div className="flex items-center justify-end">
          <AuthBar />
        </div>
        <p className="text-sm font-semibold uppercase tracking-[0.2em] text-slate-500 dark:text-slate-400">
          Urodin Tech Systems
        </p>
        <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">
          MOVA
        </h1>
        <p className="max-w-xl text-lg text-slate-600 dark:text-slate-300">
          Management &amp; Operations Value Application. Foundation 0.1 shell
          for the tenant-scoped platform.
        </p>
      </header>

      <section className="grid gap-4 sm:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            API
          </h2>
          <p className="mt-2 flex items-center gap-2 text-lg font-medium">
            <span
              className={`inline-block h-2.5 w-2.5 rounded-full ${
                online ? "bg-emerald-500" : "bg-rose-500"
              }`}
              aria-hidden="true"
            />
            {online ? "Online" : "Unreachable"}
          </p>
          <p className="mt-1 break-all text-sm text-slate-500 dark:text-slate-400">
            {getApiBaseUrl()}
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Status
          </h2>
          <p className="mt-2 text-lg font-medium">Foundation 0.1</p>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Tenant isolation, audit trail and transactional outbox are wired in
            the backend.
          </p>
        </div>
      </section>

      <footer className="text-sm text-slate-500 dark:text-slate-400">
        Internal product. Do not use real client or patient data in development.
      </footer>
    </main>
  );
}
