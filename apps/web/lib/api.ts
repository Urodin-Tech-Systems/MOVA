export function getApiBaseUrl(): string {
  return process.env.MOVA_API_BASE_URL ?? "http://127.0.0.1:8000";
}

export async function fetchApiHealth(): Promise<"online" | "unreachable"> {
  try {
    const response = await fetch(`${getApiBaseUrl()}/api/v1/health/live`, {
      cache: "no-store",
    });
    return response.ok ? "online" : "unreachable";
  } catch {
    return "unreachable";
  }
}
