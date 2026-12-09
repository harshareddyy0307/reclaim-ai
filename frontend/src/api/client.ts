export const demo =
  import.meta.env.DEV &&
  (import.meta.env.MODE === "demo" ||
    import.meta.env.VITE_USE_MOCKS === "true");
const base = (import.meta.env.VITE_API_BASE || "/api").replace(/\/$/, "");
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code = "request_failed",
  ) {
    super(message);
  }
}
export async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  if (!path.startsWith("/") || path.startsWith("//"))
    throw new Error("Invalid API path");
  if (import.meta.env.DEV && demo) {
    const { mockRequest } = await import("./mock");
    return mockRequest<T>(path, options);
  }
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (options.method && options.method !== "GET") {
    headers.set("X-Reclaim-Request", "1");
    if (typeof options.body === "string")
      headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(base + path, {
      ...options,
      credentials: "include",
      cache: "no-store",
      headers,
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(
      0,
      "Cannot reach ReclaimAI. Check your connection and try again.",
    );
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      typeof body?.error?.message === "string"
        ? body.error.message
        : "The request could not be completed.",
      body?.error?.code,
    );
  }
  if (response.status === 204) return undefined as T;
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw new ApiError(
      502,
      "The API is unavailable. Try again when the service is connected.",
    );
  return response.json() as Promise<T>;
}
export function post<T>(path: string, body?: unknown, signal?: AbortSignal) {
  return request<T>(path, {
    method: "POST",
    signal,
    body:
      body instanceof FormData
        ? body
        : body === undefined
          ? undefined
          : JSON.stringify(body),
  });
}
export function authUrl(next: string) {
  return (
    base +
    "/auth/login?returnTo=" +
    encodeURIComponent(
      /^\/(?:app|admin)(?:[/?]|$)/.test(next) && !next.includes("\\")
        ? next
        : "/app",
    )
  );
}
export function message(error: unknown) {
  return error instanceof Error
    ? error.message
    : "Something went wrong. Please retry.";
}
export function idPath(id: string) {
  return encodeURIComponent(id);
}
export function safeImage(input: string | null) {
  if (!input) return undefined;
  try {
    const url = new URL(input, window.location.origin);
    return (url.origin === window.location.origin ||
      url.protocol === "https:") &&
      ["https:", "http:"].includes(url.protocol)
      ? url.href
      : undefined;
  } catch {
    return undefined;
  }
}
