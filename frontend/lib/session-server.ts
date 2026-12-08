/** Server-only helpers for the /api/session/* route handlers (backend-for-frontend pattern). */
import { cookies } from "next/headers";

export const BACKEND_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const REFRESH_COOKIE = "aera_rt";

const SEVEN_DAYS = 60 * 60 * 24 * 7;

export async function setRefreshCookie(value: string) {
  (await cookies()).set(REFRESH_COOKIE, value, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/api/session", // only sent to the session handlers, never to page routes
    maxAge: SEVEN_DAYS,
  });
}

export async function clearRefreshCookie() {
  (await cookies()).delete({ name: REFRESH_COOKIE, path: "/api/session" });
}

export async function readRefreshCookie() {
  return (await cookies()).get(REFRESH_COOKIE)?.value;
}

/** Server-to-server call to the FastAPI backend, forwarding the client IP so rate limits stay per-client. */
export async function backendPost(path: string, body: unknown, req: Request): Promise<Response> {
  // Vercel sets x-forwarded-for itself; its first entry is the real client. The shared secret lets the API
  // trust X-Client-IP only from this server (never from a browser). Neither value reaches client code.
  const clientIp = req.headers.get("x-forwarded-for")?.split(",")[0]?.trim();
  const secret = process.env.BFF_SHARED_SECRET;
  return fetch(`${BACKEND_URL}/api/v1${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(clientIp && secret ? { "X-Client-IP": clientIp, "X-BFF-Secret": secret } : {}),
    },
    body: JSON.stringify(body),
    cache: "no-store",
  });
}

export function errorResponse(status: number, code: string, message: string) {
  return Response.json({ error: { code, message, request_id: null, details: null } }, { status });
}
