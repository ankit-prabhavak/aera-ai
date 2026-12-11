import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ChatPanel } from "@/components/chat-panel";

const apiMock = vi.fn();
const streamMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api: (...a: unknown[]) => apiMock(...a),
  apiStream: (...a: unknown[]) => streamMock(...a),
}));

function sse(events: object[]) {
  const text = events.map((e) => `event: ${(e as { type: string }).type}\ndata: ${JSON.stringify(e)}\n\n`).join("");
  return new Response(new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode(text)); c.close(); } }));
}

const cite = { number: 1, document_id: "d", document_name: "leave.txt", chunk_id: "c1", page_number: 2, section_name: null, excerpt: "twenty days of leave", score: 0.9 };

describe("ChatPanel", () => {
  beforeEach(() => {
    apiMock.mockReset();
    streamMock.mockReset();
  });

  it("streams an answer, replaces it with the verified text, and shows citations", async () => {
    streamMock.mockResolvedValue(
      sse([
        { type: "start", conversation_id: "conv1" },
        { type: "token", text: "Twenty days [1] [9]." },
        { type: "done", message_id: "m1", answer: "Twenty days [1] .", citations: [cite], meta: { grounded: true, warnings: [] } },
      ]),
    );
    render(<ChatPanel workspaceId="w1" role="member" />);
    await userEvent.type(screen.getByLabelText("Your question"), "How much leave?");
    await userEvent.click(screen.getByRole("button", { name: /ask/i }));
    expect(await screen.findByText("Twenty days [1] .")).toBeInTheDocument();
    expect(screen.queryByText(/\[9\]/)).not.toBeInTheDocument();
    expect(screen.getByText(/leave\.txt, page 2/)).toBeInTheDocument();
    expect(streamMock).toHaveBeenCalledWith("/workspaces/w1/chat", { question: "How much leave?", conversation_id: null });
  });

  it("sends the conversation id on follow-ups", async () => {
    streamMock.mockImplementation(async () =>
      sse([{ type: "start", conversation_id: "conv1" }, { type: "done", message_id: "m", answer: "ok", citations: [], meta: {} }]),
    );
    render(<ChatPanel workspaceId="w1" role="member" />);
    const box = screen.getByLabelText("Your question");
    await userEvent.type(box, "first");
    await userEvent.click(screen.getByRole("button", { name: /ask/i }));
    await screen.findByText("ok");
    await userEvent.type(box, "second");
    await userEvent.click(screen.getByRole("button", { name: /ask/i }));
    await waitFor(() => expect(streamMock).toHaveBeenCalledTimes(2));
    expect(streamMock.mock.calls[1][1]).toEqual({ question: "second", conversation_id: "conv1" });
  });

  it("shows the degraded-mode notice and ungrounded warning", async () => {
    streamMock.mockResolvedValue(
      sse([{ type: "done", message_id: "m", answer: "passages", citations: [], meta: { degraded: true, warnings: ["no_citations"] } }]),
    );
    render(<ChatPanel workspaceId="w1" role="admin" />);
    await userEvent.type(screen.getByLabelText("Your question"), "q");
    await userEvent.click(screen.getByRole("button", { name: /ask/i }));
    expect(await screen.findByText(/AI generation is unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/could not be verified/)).toBeInTheDocument();
  });

  it("shows an error when the request fails", async () => {
    streamMock.mockRejectedValue(new Error("boom"));
    render(<ChatPanel workspaceId="w1" role="member" />);
    await userEvent.type(screen.getByLabelText("Your question"), "q");
    await userEvent.click(screen.getByRole("button", { name: /ask/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong.");
  });

  it("submits feedback on an answer", async () => {
    apiMock.mockResolvedValue(undefined);
    streamMock.mockResolvedValue(sse([{ type: "done", message_id: "m1", answer: "a", citations: [], meta: {} }]));
    render(<ChatPanel workspaceId="w1" role="member" />);
    await userEvent.type(screen.getByLabelText("Your question"), "q");
    await userEvent.click(screen.getByRole("button", { name: /ask/i }));
    await userEvent.click(await screen.findByRole("button", { name: "Helpful" }));
    expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/messages/m1/feedback", { method: "POST", body: { rating: 1 } });
  });

  it("does not let viewers ask", () => {
    render(<ChatPanel workspaceId="w1" role="viewer" />);
    expect(screen.queryByLabelText("Your question")).not.toBeInTheDocument();
    expect(screen.getByText(/cannot ask the assistant/)).toBeInTheDocument();
  });
});

describe("ChatPanel security notices", () => {
  it("tells the user when suspicious passages or unsafe output were handled", async () => {
    streamMock.mockReset();
    streamMock.mockResolvedValue(
      sse([{ type: "done", message_id: "m", answer: "ok [1]", citations: [cite], meta: { warnings: ["suspicious_passages_flagged", "unsafe_output_removed"] } }]),
    );
    render(<ChatPanel workspaceId="w1" role="member" />);
    await userEvent.type(screen.getByLabelText("Your question"), "q");
    await userEvent.click(screen.getByRole("button", { name: /ask/i }));
    expect(await screen.findByText(/instruction-like text/)).toBeInTheDocument();
    expect(screen.getByText(/Links, images or internal instructions/)).toBeInTheDocument();
  });
});

describe("ChatPanel history", () => {
  beforeEach(() => {
    apiMock.mockReset();
    streamMock.mockReset();
  });

  it("lists past conversations and reopens one with its stored citations", async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path.startsWith("/workspaces/w1/conversations?"))
        return { items: [{ id: "c9", title: "Leave policy", updated_at: "2026-01-01T00:00:00Z" }], total: 1, limit: 50, offset: 0 };
      if (path === "/workspaces/w1/conversations/c9")
        return {
          messages: [
            { id: "u1", role: "user", content: "How much leave?", citations: [], meta: {} },
            { id: "a1", role: "assistant", content: "Twenty days [1].", citations: [cite], meta: { warnings: [] } },
          ],
        };
      return undefined;
    });
    render(<ChatPanel workspaceId="w1" role="member" />);
    await userEvent.click(await screen.findByRole("button", { name: "Leave policy" }));
    expect(await screen.findByText("Twenty days [1].")).toBeInTheDocument();
    expect(screen.getByText("How much leave?")).toBeInTheDocument();
    expect(screen.getByText(/leave\.txt, page 2/)).toBeInTheDocument();
  });

  it("sends a suggestion as a question", async () => {
    apiMock.mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 });
    streamMock.mockResolvedValue(sse([{ type: "done", message_id: "m", answer: "ok", citations: [], meta: {} }]));
    render(<ChatPanel workspaceId="w1" role="member" />);
    await userEvent.click(screen.getByRole("button", { name: /Summarize the key points/ }));
    await waitFor(() => expect(streamMock).toHaveBeenCalled());
    expect(streamMock.mock.calls[0][1].question).toMatch(/Summarize the key points/);
  });

  it("deletes a conversation after confirmation", async () => {
    apiMock.mockImplementation(async (path: string, opts?: { method?: string }) => {
      if (opts?.method === "DELETE") return undefined;
      return { items: [{ id: "c9", title: "Old chat", updated_at: "2026-01-01T00:00:00Z" }], total: 1, limit: 50, offset: 0 };
    });
    render(<ChatPanel workspaceId="w1" role="member" />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete conversation Old chat" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/conversations/c9", { method: "DELETE" }));
  });
});
