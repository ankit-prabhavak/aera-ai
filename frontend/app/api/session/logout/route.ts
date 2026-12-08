import { backendPost, clearRefreshCookie, readRefreshCookie } from "@/lib/session-server";

export async function POST(req: Request) {
  const token = await readRefreshCookie();
  if (token) {
    // Best effort: revoke server-side, but always clear the cookie locally.
    await backendPost("/auth/logout", { refresh_token: token }, req).catch(() => null);
  }
  await clearRefreshCookie();
  return new Response(null, { status: 204 });
}
