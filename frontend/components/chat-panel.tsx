"use client";

import { Loader2, MessageSquare, SendHorizontal, ThumbsDown, ThumbsUp } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api, ApiError, apiStream } from "@/lib/api";
import { readEvents } from "@/lib/sse";
import type { AnswerMeta, ChatEvent, Citation, Role } from "@/lib/types";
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
  const busy = turns.some((t) => t.streaming);
  const endRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [turns]);

  const patch = (id: string, change: (t: Turn) => Partial<Turn>) =>
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...change(t) } : t)));

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    const text = question.trim();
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

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2">
          <MessageSquare className="size-4" aria-hidden /> Ask your documents
        </CardTitle>
        {turns.length > 0 ? (
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => {
              setTurns([]);
              setConversationId(null);
            }}
          >
            New conversation
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className="space-y-4">
        {turns.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Answers are drawn only from this workspace&apos;s indexed documents and cite their sources.
          </p>
        ) : (
          <div className="max-h-[32rem] space-y-6 overflow-y-auto pr-1" aria-live="polite">
            {turns.map((t) => (
              <TurnView key={t.id} turn={t} onRate={rate} />
            ))}
            <div ref={endRef} />
          </div>
        )}
        {canAsk ? (
          <form onSubmit={ask} className="flex gap-2">
            <label htmlFor="question" className="sr-only">
              Your question
            </label>
            <input
              id="question"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              maxLength={2000}
              placeholder="What does our leave policy say about carry-over?"
              className="h-10 min-w-0 flex-1 rounded-md border border-border bg-background px-3 text-sm"
            />
            <Button type="submit" disabled={busy || !question.trim()}>
              {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <SendHorizontal className="size-4" aria-hidden />}
              <span className="ml-2">Ask</span>
            </Button>
          </form>
        ) : (
          <p className="text-sm text-muted-foreground">Viewers can read documents but cannot ask the assistant.</p>
        )}
      </CardContent>
    </Card>
  );
}

function TurnView({ turn, onRate }: { turn: Turn; onRate: (t: Turn, r: 1 | -1) => void }) {
  const warnings = (turn.meta?.warnings ?? []).map((w) => WARNINGS[w]).filter((w): w is string => Boolean(w));
  return (
    <div className="space-y-2">
      <p className="ml-auto w-fit max-w-[85%] rounded-lg bg-muted px-3 py-2 text-sm">{turn.question}</p>
      <div className="space-y-2 text-sm">
        {turn.streaming && !turn.answer ? (
          <p className="text-muted-foreground">{turn.stage === "generating" ? "Writing an answer…" : "Searching your documents…"}</p>
        ) : (
          <p className="whitespace-pre-wrap">{turn.answer}</p>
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
          <ol className="space-y-1.5 border-t border-border pt-2" aria-label="Sources">
            {turn.citations.map((c) => (
              <li key={c.chunk_id} className="text-xs">
                <details>
                  <summary className="cursor-pointer">
                    <span className="font-medium">[{c.number}]</span> {c.document_name}
                    {c.page_number != null ? `, page ${c.page_number}` : ""}
                  </summary>
                  <blockquote className="mt-1 border-l-2 border-border pl-2 text-muted-foreground">{c.excerpt}</blockquote>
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
