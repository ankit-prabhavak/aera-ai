/**
 * Browser API client.
 *
 * The access token lives only in memory (never localStorage). The long-lived refresh
 * token is an httpOnly cookie managed by the Next.js /api/session/* route handlers, so
 * page scripts cannot read it. On a 401 the client refreshes once (single-flight) and
 * retries the request.
 */
import type { SessionResponse } from "@/lib/types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

let accessToken: string | null = null;
let refreshInFlight: Promise<boolean> | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function getAccessToken() {
  return accessToken;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId?: string | null,
    public details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    const err = body?.error;
    if (err) return new ApiError(res.status, err.code ?? "error", err.message ?? res.statusText, err.request_id, err.details);
  } catch {
    // non-JSON error body
  }
  return new ApiError(res.status, "error", res.statusText || "Request failed");
}

/** Exchange the httpOnly refresh cookie for a new access token. Concurrent callers share one request. */
export function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const res = await fetch("/api/session/refresh", { method: "POST" });
        if (!res.ok) {
          accessToken = null;
          return false;
        }
        const data = (await res.json()) as Pick<SessionResponse, "access_token">;
        accessToken = data.access_token;
        return true;
      } catch {
        return false;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  /** A FormData body is sent as multipart (the browser sets the boundary); anything else as JSON. */
  body?: unknown;
}

export async function api<T>(path: string, { method = "GET", body }: RequestOptions = {}): Promise<T> {
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  const send = () =>
    fetch(`${API_URL}/api/v1${path}`, {
      method,
      headers: {
        ...(body !== undefined && !isForm ? { "Content-Type": "application/json" } : {}),
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
    });

  let res: Response;
  try {
    res = await send();
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
  }

  if (res.status === 401 && (await refreshSession())) {
    res = await send();
  }
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Calls the same-origin session handlers (login/register/logout). */
export async function sessionRequest<T>(action: "login" | "register" | "logout" | "mfa", body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/session/${action}`, {
      method: "POST",
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
  }
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** POST that returns the raw streaming Response (for SSE). Refreshes the session once on 401. */
export async function apiStream(path: string, body: unknown, signal?: AbortSignal): Promise<Response> {
  const send = () =>
    fetch(`${API_URL}/api/v1${path}`, {
      method: "POST",
      signal,
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      body: JSON.stringify(body),
    });
  let res: Response;
  try {
    res = await send();
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
  }
  if (res.status === 401 && (await refreshSession())) res = await send();
  if (!res.ok) throw await toApiError(res);
  return res;
}

/** Authenticated GET that returns the file as a Blob plus its server-suggested filename (for exports). */
export async function apiDownload(path: string): Promise<{ blob: Blob; filename: string }> {
  const send = () =>
    fetch(`${API_URL}/api/v1${path}`, { headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {} });
  let res: Response;
  try {
    res = await send();
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
  }
  if (res.status === 401 && (await refreshSession())) res = await send();
  if (!res.ok) throw await toApiError(res);
  const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "");
  return { blob: await res.blob(), filename: match?.[1] ?? "export" };
}
