import { backendPost, errorResponse, setRefreshCookie } from "@/lib/session-server";

export async function POST(req: Request) {
  const body = await req.json().catch(() => null);
  if (!body) return errorResponse(400, "bad_request", "Invalid request body");

  let res: Response;
  try {
    res = await backendPost("/auth/login", body, req);
  } catch {
    return errorResponse(502, "upstream_unreachable", "The API is unreachable. Please try again shortly.");
  }
  const data = await res.json().catch(() => null);
  if (res.ok && data?.mfa_required && data?.mfa_token) {
    // Password accepted but no session yet: hand the short-lived challenge to the page, set no cookie.
    return Response.json({ mfa_required: true, mfa_token: data.mfa_token });
  }
  if (!res.ok || !data?.tokens) {
    return Response.json(data ?? { error: { code: "error", message: "Login failed" } }, { status: res.status });
  }

  await setRefreshCookie(data.tokens.refresh_token);
  // The refresh token never reaches page JavaScript; only the short-lived access token does.
  return Response.json({ user: data.user, access_token: data.tokens.access_token, expires_in: data.tokens.expires_in });
}
