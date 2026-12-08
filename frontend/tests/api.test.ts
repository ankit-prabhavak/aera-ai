import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, getAccessToken, setAccessToken } from "@/lib/api";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("api client", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    setAccessToken("old-token");
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
    setAccessToken(null);
  });

  it("sends the bearer token and parses JSON", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { ok: true }));
    await expect(api("/users/me")).resolves.toEqual({ ok: true });
    const headers = fetchMock.mock.calls[0][1].headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer old-token");
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "expired" } }))
      .mockResolvedValueOnce(json(200, { access_token: "new-token", expires_in: 900 })) // /api/session/refresh
      .mockResolvedValueOnce(json(200, { id: "u1" }));

    await expect(api("/users/me")).resolves.toEqual({ id: "u1" });
    expect(fetchMock.mock.calls[1][0]).toBe("/api/session/refresh");
    expect(getAccessToken()).toBe("new-token");
    const retryHeaders = fetchMock.mock.calls[2][1].headers as Record<string, string>;
    expect(retryHeaders.Authorization).toBe("Bearer new-token");
  });

  it("shares one refresh request between concurrent 401s", async () => {
    fetchMock.mockImplementation(async (url: string, init?: { headers?: Record<string, string> }) => {
      if (url === "/api/session/refresh") return json(200, { access_token: "fresh", expires_in: 900 });
      return init?.headers?.Authorization === "Bearer fresh"
        ? json(200, { ok: true })
        : json(401, { error: { code: "unauthorized", message: "expired" } });
    });

    await Promise.all([api("/workspaces"), api("/users/me"), api("/workspaces/x")]);
    const refreshCalls = fetchMock.mock.calls.filter(([url]) => url === "/api/session/refresh");
    expect(refreshCalls).toHaveLength(1);
  });

  it("surfaces the 401 when refresh fails and clears the token", async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "expired" } }))
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "no session" } }));

    await expect(api("/users/me")).rejects.toMatchObject({ status: 401, code: "unauthorized" });
    expect(getAccessToken()).toBeNull();
  });

  it("maps the backend error envelope to ApiError", async () => {
    fetchMock.mockResolvedValueOnce(
      json(409, { error: { code: "conflict", message: "Already a member", request_id: "r1", details: null } }),
    );
    const err = await api("/x", { method: "POST", body: {} }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: "conflict", message: "Already a member", requestId: "r1" });
  });

  it("reports network failures with a friendly message", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(api("/x")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("returns undefined for 204 responses", async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await expect(api("/x", { method: "DELETE" })).resolves.toBeUndefined();
  });
});

describe("api client multipart uploads", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    setAccessToken("tok");
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
    setAccessToken(null);
  });

  it("sends FormData untouched and lets the browser set the multipart boundary", async () => {
    fetchMock.mockResolvedValueOnce(json(202, { id: "d1" }));
    const form = new FormData();
    form.append("file", new File(["hello"], "a.txt", { type: "text/plain" }));
    await api("/workspaces/w/documents", { method: "POST", body: form });
    const init = fetchMock.mock.calls[0][1];
    expect(init.body).toBe(form);
    expect(init.headers["Content-Type"]).toBeUndefined(); // an explicit JSON type would break the boundary
    expect(init.headers.Authorization).toBe("Bearer tok");
  });
});
