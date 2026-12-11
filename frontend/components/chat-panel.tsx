"use client";

import { History as HistoryIcon, Loader2, MessageSquarePlus, SendHorizontal, ThumbsDown, ThumbsUp, Trash2, X } from "lucide-react";
import * as React from "react";

import { useConfirm } from "@/components/confirm-dialog";
import { Markdown } from "@/components/markdown";
import { Button } from "@/components/ui/button";
import { api, ApiError, apiStream } from "@/lib/api";
import { readEvents } from "@/lib/sse";
import type { AnswerMeta, ChatEvent, Citation, Page, Role } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Turn {
  id: string;
  question: string;
  answer: string;
  citations: Citation[];
  meta?: AnswerMeta;
  messageId?: string;
  stage?: string;
  streaming: boolean;
  error?: string;
  rating?: 1 | -1;
}

interface ConversationSummary {
  id: string;
  title: string;
  updated_at: string;
}

interface StoredMessage {
  id: string;
  role: string;
  content: string;
  citations: Citation[];
  meta: AnswerMeta;
}

const SUGGESTIONS = [
  "Summarize the key points of the most recent document.",
  "What are the main rules or requirements described here?",
  "Which documents mention deadlines or dates?",
];

/** Rebuilds question/answer turns from stored messages. */
function toTurns(messages: StoredMessage[]): Turn[] {
  const turns: Turn[] = [];
  for (const m of messages) {
    if (m.role === "user") turns.push({ id: m.id, question: m.content, answer: "", citations: [], streaming: false });
    else if (turns.length > 0)
      Object.assign(turns[turns.length - 1], { answer: m.content, citations: m.citations ?? [], meta: m.meta ?? {}, messageId: m.id });
  }
  return turns;
}

const WARNINGS: Record<string, string> = {
  no_citations: "This answer cites no source, so it could not be verified against your documents.",
  semantic_search_unavailable: "Semantic search was unavailable; results used keyword matching only.",
  invalid_citations_removed: "Some references the model made did not match any source and were removed.",
  suspicious_passages_flagged: "Some source passages contained instruction-like text; it was treated as data only.",
  unsafe_output_removed: "Links, images or internal instructions in the AI output were removed.",
  answer_interrupted: "The answer was cut short by an AI provider error.",
};

export function ChatPanel({ workspaceId, role }: { workspaceId: string; role: Role }) {
  const canAsk = role !== "viewer";
  const [turns, setTurns] = React.useState<Turn[]>([]);
  const [question, setQuestion] = React.useState("");
  const [conversationId, setConversationId] = React.useState<string | null>(null);
  const [history, setHistory] = React.useState<ConversationSummary[]>([]);
  const [historyError, setHistoryError] = React.useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = React.useState(false);
  const { confirm, dialog } = useConfirm();
  const busy = turns.some((t) => t.streaming);
  const scrollContainerRef = React.useRef<HTMLDivElement>(null);

  const loadHistory = React.useCallback(async () => {
    try {
      const page = await api<Page<ConversationSummary>>(`/workspaces/${workspaceId}/conversations?limit=50`);
      setHistory(Array.isArray(page?.items) ? page.items : []);
      setHistoryError(null);
    } catch {
      setHistoryError("Could not load past conversations.");
    }
  }, [workspaceId]);

  React.useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  // Keep the newest content in view. Scrolling happens after layout so that
  // streamed markdown that changes height after render is still included.
  React.useEffect(() => {
    const container = scrollContainerRef.current;
    if (!container) return;
    const frame = requestAnimationFrame(() => {
      container.scrollTo({ top: container.scrollHeight });
    });
    return () => cancelAnimationFrame(frame);
  }, [turns]);

  const patch = (id: string, change: (t: Turn) => Partial<Turn>) =>
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...change(t) } : t)));

  async function send(text: string) {
    text = text.trim();
    if (!text || busy) return;
    const id = crypto.randomUUID();
    setQuestion("");
    setTurns((all) => [...all, { id, question: text, answer: "", citations: [], streaming: true, stage: "retrieving" }]);
    try {
      const res = await apiStream(`/workspaces/${workspaceId}/chat`, { question: text, conversation_id: conversationId });
      for await (const ev of readEvents<ChatEvent>(res)) {
        if (ev.type === "start") setConversationId(ev.conversation_id);
        else if (ev.type === "status") patch(id, () => ({ stage: ev.stage }));
        else if (ev.type === "token") patch(id, (t) => ({ answer: t.answer + ev.text }));
        else if (ev.type === "error") patch(id, () => ({ error: ev.message, streaming: false }));
        else if (ev.type === "done")
          // The server's verified text replaces what streamed: invalid [n] markers are stripped there.
          patch(id, () => ({ answer: ev.answer, citations: ev.citations, meta: ev.meta, messageId: ev.message_id, streaming: false, stage: undefined }));
      }
      patch(id, (t) => (t.streaming ? { streaming: false, error: t.answer ? "The connection ended early." : "No answer was received." } : {}));
    } catch (err) {
      patch(id, () => ({ streaming: false, error: err instanceof ApiError ? err.message : "Something went wrong." }));
    }
    void loadHistory();
  }

  async function rate(turn: Turn, rating: 1 | -1) {
    if (!turn.messageId) return;
    patch(turn.id, () => ({ rating }));
    try {
      await api(`/workspaces/${workspaceId}/messages/${turn.messageId}/feedback`, { method: "POST", body: { rating } });
    } catch {
      patch(turn.id, () => ({ rating: undefined }));
    }
  }

  function startNew() {
    setTurns([]);
    setConversationId(null);
    setHistoryOpen(false);
  }

  async function open(id: string) {
    if (busy || id === conversationId) {
      setHistoryOpen(false);
      return;
    }
    try {
      const convo = await api<{ messages: StoredMessage[] }>(`/workspaces/${workspaceId}/conversations/${id}`);
      setTurns(toTurns(convo.messages));
      setConversationId(id);
      setHistoryOpen(false);
    } catch {
      setHistoryError("Could not open that conversation.");
    }
  }

  async function remove(id: string) {
    if (!(await confirm({ title: "Delete this conversation?", message: "This cannot be undone.", confirmLabel: "Delete", danger: true }))) return;
    try {
      await api(`/workspaces/${workspaceId}/conversations/${id}`, { method: "DELETE" });
      if (id === conversationId) startNew();
      await loadHistory();
    } catch {
      setHistoryError("Could not delete that conversation.");
    }
  }

  /** Shared conversation list used by the desktop sidebar and the mobile history panel. */
  function renderHistoryList(mobile: boolean) {
    return (
      <ul className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
        {history.map((c) => (
          <li key={c.id} className="group flex items-center">
            <button
              type="button"
              onClick={() => open(c.id)}
              aria-current={c.id === conversationId ? "true" : undefined}
              className={cn(
                "min-w-0 flex-1 truncate rounded-md px-3 py-2 text-left text-sm hover:bg-muted",
                mobile && "py-3",
                c.id === conversationId && "bg-muted font-medium",
              )}
            >
              {c.title}
            </button>
            <button
              type="button"
              aria-label={`Delete conversation ${c.title}`}
              onClick={() => remove(c.id)}
              className={cn(
                "rounded-md p-2 text-muted-foreground hover:text-danger focus-visible:opacity-100",
                mobile ? "opacity-100" : "opacity-0 group-hover:opacity-100",
              )}
            >
              <Trash2 className="size-4" aria-hidden />
            </button>
          </li>
        ))}
        {history.length === 0 && !historyError ? (
          <li className="px-3 py-2 text-sm text-muted-foreground">Past conversations appear here.</li>
        ) : null}
        {historyError ? (
          <li role="alert" className="px-3 py-2 text-sm text-danger">
            {historyError}
          </li>
        ) : null}
      </ul>
    );
  }

  return (
    <div className="grid h-[calc(100dvh-9rem)] min-h-[24rem] w-full min-w-0 grid-cols-1 grid-rows-[minmax(0,1fr)] overflow-hidden rounded-xl border border-border bg-card md:h-[calc(100vh-15rem)] md:min-h-[34rem] md:grid-cols-[15rem_minmax(0,1fr)]">
      {dialog}
      <aside className="hidden min-h-0 flex-col border-r border-border md:flex" aria-label="Conversations">
        <div className="p-3">
          <Button variant="outline" size="sm" className="w-full justify-start" disabled={busy} onClick={startNew}>
            <MessageSquarePlus className="size-4" aria-hidden />
            New conversation
          </Button>
        </div>
        {renderHistoryList(false)}
      </aside>

      <section className="relative flex min-h-0 min-w-0 flex-col overflow-hidden" aria-label="Conversation">
        {/* Mobile-only bar: the sidebar is hidden below md, so history and "new" live here. */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-2 py-1.5 md:hidden">
          <Button variant="ghost" size="sm" onClick={() => setHistoryOpen(true)} aria-label="Open past conversations">
            <HistoryIcon className="size-4" aria-hidden />
            History
          </Button>
          <Button variant="outline" size="sm" disabled={busy} onClick={startNew}>
            <MessageSquarePlus className="size-4" aria-hidden />
            New
          </Button>
        </div>

        {/* Mobile history panel */}
        {historyOpen ? (
          <div className="absolute inset-0 z-20 flex flex-col bg-card md:hidden" role="dialog" aria-label="Past conversations">
            <div className="flex shrink-0 items-center justify-between border-b border-border px-3 py-2">
              <h2 className="text-sm font-medium">Past conversations</h2>
              <Button variant="ghost" size="sm" onClick={() => setHistoryOpen(false)} aria-label="Close past conversations">
                <X className="size-4" aria-hidden />
              </Button>
            </div>
            <div className="shrink-0 p-3">
              <Button variant="outline" size="sm" className="w-full justify-start" disabled={busy} onClick={startNew}>
                <MessageSquarePlus className="size-4" aria-hidden />
                New conversation
              </Button>
            </div>
            {renderHistoryList(true)}
          </div>
        ) : null}

        <div
          ref={scrollContainerRef}
          className="min-h-0 min-w-0 flex-1 overflow-x-hidden overflow-y-auto overscroll-contain px-3 py-4 [-ms-overflow-style:none] [scrollbar-width:none] sm:px-8 sm:py-6 [&::-webkit-scrollbar]:hidden"
          aria-live="polite"
        >
          {turns.length === 0 ? (
            <div className="mx-auto flex h-full max-w-xl flex-col justify-center gap-6">
              <div className="space-y-2">
                <h2 className="font-serif text-3xl font-medium tracking-tight">What would you like to know?</h2>
                <p className="text-muted-foreground">
                  Answers come only from this workspace&apos;s indexed documents, with the source passage beside each one.
                </p>
              </div>
              {canAsk ? (
                <ul className="flex flex-col gap-2">
                  {SUGGESTIONS.map((sug) => (
                    <li key={sug}>
                      <button
                        type="button"
                        onClick={() => void send(sug)}
                        className="w-full rounded-lg border border-border px-4 py-2.5 text-left text-sm hover:border-accent hover:bg-muted"
                      >
                        {sug}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-8">
              {turns.map((t) => (
                <TurnView key={t.id} turn={t} onRate={rate} />
              ))}
            </div>
          )}
        </div>

        <div className="shrink-0 border-t border-border p-2 pb-[calc(0.5rem+env(safe-area-inset-bottom))] sm:p-4 sm:px-8">
          {canAsk ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void send(question);
              }}
              className="mx-auto flex max-w-3xl items-end gap-2 rounded-xl border border-border bg-background p-2 focus-within:border-accent"
            >
              <label htmlFor="question" className="sr-only">
                Your question
              </label>
              <textarea
                id="question"
                rows={1}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void send(question);
                  }
                }}
                maxLength={2000}
                placeholder="Ask about your documents"
                className="max-h-40 min-h-9 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none"
              />
              <Button type="submit" size="sm" disabled={busy || !question.trim()} aria-label="Ask">
                {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <SendHorizontal className="size-4" aria-hidden />}
              </Button>
            </form>
          ) : (
            <p className="text-center text-sm text-muted-foreground">Viewers can read documents but cannot ask the assistant.</p>
          )}
          <p className="mt-2 text-center text-xs text-muted-foreground">AI can make mistakes. Check the cited passages.</p>
        </div>
      </section>
    </div>
  );
}

function TurnView({ turn, onRate }: { turn: Turn; onRate: (t: Turn, r: 1 | -1) => void }) {
  const warnings = (turn.meta?.warnings ?? []).map((w) => WARNINGS[w]).filter((w): w is string => Boolean(w));
  return (
    <div className="space-y-2">
      <p className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap rounded-2xl bg-muted px-4 py-2.5 text-sm">{turn.question}</p>
      <div className="space-y-3 text-[0.9375rem] leading-relaxed">
        {turn.streaming && !turn.answer ? (
          <p className="text-muted-foreground">{turn.stage === "generating" ? "Writing an answer…" : "Searching your documents…"}</p>
        ) : (
          <Markdown text={turn.answer} />
        )}
        {turn.error ? (
          <p role="alert" className="text-danger">
            {turn.error}
          </p>
        ) : null}
        {turn.meta?.degraded ? (
          <p className="rounded-md border border-border px-2 py-1 text-xs text-muted-foreground">
            AI generation is unavailable, so these are the most relevant passages rather than a written answer.
          </p>
        ) : null}
        {warnings.map((w) => (
          <p key={w} className="text-xs text-muted-foreground">
            {w}
          </p>
        ))}
        {turn.citations.length > 0 ? (
          <ol className="space-y-2 border-t border-border pt-3" aria-label="Sources">
            {turn.citations.map((c) => (
              <li key={c.chunk_id} className="rounded-lg border border-border text-xs">
                <details className="group">
                  <summary className="cursor-pointer list-none px-3 py-2 hover:bg-muted">
                    <span className="mr-1.5 inline-flex size-5 items-center justify-center rounded bg-accent/10 font-medium text-accent">
                      {c.number}
                    </span>
                    {c.document_name}
                    {c.page_number != null ? `, page ${c.page_number}` : ""}
                  </summary>
                  <blockquote className="border-t border-border px-3 py-3 font-serif text-sm leading-relaxed">
                    <span className="cited-mark sweep px-0.5">{c.excerpt}</span>
                  </blockquote>
                </details>
              </li>
            ))}
          </ol>
        ) : null}
        {turn.messageId ? (
          <div className="flex gap-1">
            {([1, -1] as const).map((r) => (
              <Button
                key={r}
                variant="ghost"
                size="sm"
                aria-label={r === 1 ? "Helpful" : "Not helpful"}
                aria-pressed={turn.rating === r}
                className={cn(turn.rating === r && "bg-muted")}
                onClick={() => onRate(turn, r)}
              >
                {r === 1 ? <ThumbsUp className="size-4" aria-hidden /> : <ThumbsDown className="size-4" aria-hidden />}
              </Button>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}