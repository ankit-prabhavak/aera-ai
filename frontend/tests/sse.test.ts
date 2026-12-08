import { describe, expect, it } from "vitest";

import { readEvents, SseParser } from "@/lib/sse";

describe("SseParser", () => {
  it("parses complete events and buffers partial ones across chunks", () => {
    const p = new SseParser();
    expect(p.push('event: token\ndata: {"a":1}\n\nevent: do')).toEqual([{ event: "token", data: '{"a":1}' }]);
    expect(p.push('ne\ndata: {"b":2}\n\n')).toEqual([{ event: "done", data: '{"b":2}' }]);
  });

  it("handles CRLF, comments and multi-line data", () => {
    const p = new SseParser();
    expect(p.push(": keep-alive\r\n\r\ndata: one\r\ndata: two\r\n\r\n")).toEqual([{ event: "message", data: "one\ntwo" }]);
  });

  it("splits a multibyte character across stream chunks without corrupting it", async () => {
    const bytes = new TextEncoder().encode('event: token\ndata: {"text":"café"}\n\n');
    const cut = bytes.indexOf(0xc3) + 1; // mid-"é"
    const body = new ReadableStream({
      start(c) {
        c.enqueue(bytes.slice(0, cut));
        c.enqueue(bytes.slice(cut));
        c.close();
      },
    });
    const out: unknown[] = [];
    for await (const ev of readEvents(new Response(body))) out.push(ev);
    expect(out).toEqual([{ text: "café" }]);
  });

  it("skips malformed JSON events instead of aborting", async () => {
    const body = new ReadableStream({
      start(c) {
        c.enqueue(new TextEncoder().encode("data: {oops\n\ndata: {\"ok\":true}\n\n"));
        c.close();
      },
    });
    const out: unknown[] = [];
    for await (const ev of readEvents(new Response(body))) out.push(ev);
    expect(out).toEqual([{ ok: true }]);
  });
});
