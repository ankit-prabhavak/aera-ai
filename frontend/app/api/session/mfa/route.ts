import { backendPost, errorResponse, setRefreshCookie } from "@/lib/session-server";

/** Second login step: exchanges the password-step challenge plus a TOTP/recovery code for a session. */
export async function POST(req: Request) {
  const body = await req.json().catch(() => null);
  if (!body) return errorResponse(400, "bad_request", "Invalid request body");

  let res: Response;
  try {
    res = await backendPost("/auth/mfa/verify", body, req);
  } catch {
    return errorResponse(502, "upstream_unreachable", "The API is unreachable. Please try again shortly.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok || !data?.tokens) {
    return Response.json(data ?? { error: { code: "error", message: "Verification failed" } }, { status: res.status });
  }

  await setRefreshCookie(data.tokens.refresh_token);
  return Response.json({ user: data.user, access_token: data.tokens.access_token, expires_in: data.tokens.expires_in });
}
