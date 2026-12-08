import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { buildCsp, proxy } from "@/proxy";

describe("Content-Security-Policy", () => {
  it("allows scripts only from self or the request nonce, never unsafe-inline", () => {
    const csp = buildCsp("abc123");
    const script = csp.split("; ").find((d) => d.startsWith("script-src"))!;
    expect(script).toContain("'self'");
    expect(script).toContain("'nonce-abc123'");
    expect(script).not.toContain("'unsafe-inline'");
    expect(script).not.toContain("'strict-dynamic'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("base-uri 'self'");
  });

  it("issues a fresh nonce per request and passes it to the app and the browser", () => {
    const nonces = new Set<string>();
    for (let i = 0; i < 5; i++) {
      const res = proxy(new NextRequest("http://localhost:3000/login"));
      const csp = res.headers.get("content-security-policy")!;
      const nonce = /'nonce-([^']+)'/.exec(csp)![1];
      expect(nonce.length).toBeGreaterThanOrEqual(24);
      nonces.add(nonce);
    }
    expect(nonces.size).toBe(5);
  });
});
