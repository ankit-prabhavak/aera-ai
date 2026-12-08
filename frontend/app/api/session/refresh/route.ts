import {
  backendPost,
  clearRefreshCookie,
  errorResponse,
  readRefreshCookie,
  setRefreshCookie,
} from "@/lib/session-server";

export async function POST(req: Request) {
  const token = await readRefreshCookie();
  if (!token) return errorResponse(401, "unauthorized", "No active session");

  let res: Response;
  try {
    res = await backendPost("/auth/refresh", { refresh_token: token }, req);
  } catch {
    // Backend down: keep the cookie so the session survives a transient outage.
    return errorResponse(502, "upstream_unreachable", "The API is unreachable. Please try again shortly.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok || !data?.access_token) {
    if (res.status === 401) await clearRefreshCookie();
    return errorResponse(res.status === 401 ? 401 : 502, "unauthorized", "Session expired. Please sign in again.");
  }

  await setRefreshCookie(data.refresh_token); // rotation: the old token is now revoked server-side
  return Response.json({ access_token: data.access_token, expires_in: data.expires_in });
}
