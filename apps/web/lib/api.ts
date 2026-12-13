// Same-origin API helpers for the browser. The Next.js server proxies
// /api/v1/* to the API (ADR-018 proposal), so no upstream URL is ever
// exposed to the browser bundle or rendered page.

export async function fetchApiHealth(): Promise<"online" | "unreachable"> {
  try {
    const response = await fetch("/api/v1/health/live", {
      credentials: "same-origin",
      cache: "no-store",
    });
    return response.ok ? "online" : "unreachable";
  } catch {
    return "unreachable";
  }
}
