"use client";

import { CheckCircle2, Loader2, RotateCcw, ShieldCheck, XCircle } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useResource } from "@/hooks/use-resource";
import { api, ApiError } from "@/lib/api";
import type { Briefing, ExecutionStatus, Page, Role, WorkflowRun } from "@/lib/types";
import { cn } from "@/lib/utils";

const POLL_MS = 2500;
const STEP_LABEL: Record<string, string> = {
  plan: "Planned searches",
  research: "Searched documents",
  draft: "Drafted briefing",
  verify: "Checked citations",
  give_up: "Gave up after failed checks",
  approval: "Approval",
  publish: "Saved briefing",
};
const STATUS_LABEL: Record<ExecutionStatus, string> = {
  running: "Running",
  awaiting_approval: "Needs approval",
  completed: "Completed",
  rejected: "Rejected",
  failed: "Failed",
};
const OUTCOME_LABEL: Record<string, string> = {
  published: "Briefing saved",
  no_evidence: "No relevant documents were found, so nothing was drafted.",
  rejected: "Rejected by approver",
};

export function WorkflowsPanel({ workspaceId, role }: { workspaceId: string; role: Role }) {
  const canRun = role !== "viewer";
  const canApprove = role === "owner" || role === "admin";
  const base = `/workspaces/${workspaceId}`;
  const runs = useResource(
    () => (canRun ? api<Page<WorkflowRun>>(`${base}/workflows?limit=20`) : Promise.resolve<Page<WorkflowRun>>({ items: [], total: 0, limit: 20, offset: 0 })),
    `runs-${workspaceId}-${canRun}`,
  );
  const briefings = useResource(() => api<Page<Briefing>>(`${base}/briefings?limit=20`), `briefings-${workspaceId}`);
  const [goal, setGoal] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const active = runs.data?.items.some((r) => r.status === "running") ?? false;
  const { reload: reloadRuns } = runs;
  const { reload: reloadBriefings } = briefings;
  React.useEffect(() => {
    if (!active) return;
    const t = setInterval(reloadRuns, POLL_MS);
    return () => clearInterval(t);
  }, [active, reloadRuns]);

  async function act(action: () => Promise<unknown>) {
    setError(null);
    setBusy(true);
    try {
      await action();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed");
    }
    setBusy(false);
    reloadRuns();
    reloadBriefings();
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldCheck className="size-4" aria-hidden /> Research briefs
        </CardTitle>
        <p className="text-sm text-muted-foreground">
          An agent searches the documents and drafts a cited briefing. It is only saved after an owner or admin approves it.
        </p>
      </CardHeader>
      <CardContent className="space-y-5">
        {canRun ? (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              const text = goal.trim();
              if (text.length < 5) return;
              act(async () => {
                await api(`${base}/workflows`, { method: "POST", body: { goal: text } });
                setGoal("");
              });
            }}
          >
            <label htmlFor="goal" className="sr-only">
              Research goal
            </label>
            <input
              id="goal"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              maxLength={1000}
              placeholder="Brief me on our remote work and leave policies"
              className="h-10 min-w-0 flex-1 rounded-md border border-border bg-background px-3 text-sm"
            />
            <Button type="submit" disabled={busy || goal.trim().length < 5}>
              Start
            </Button>
          </form>
        ) : (
          <p className="text-sm text-muted-foreground">Viewers can read saved briefings but cannot start research.</p>
        )}
        {error ? (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        ) : null}
        {runs.error ? (
          <p role="alert" className="text-sm text-danger">
            {runs.error}
          </p>
        ) : null}

        <ul className="space-y-4">
          {runs.data?.items.map((run) => (
            <RunItem key={run.id} run={run} canApprove={canApprove} busy={busy} base={base} act={act} />
          ))}
        </ul>

        <section aria-label="Saved briefings" className="space-y-2 border-t border-border pt-4">
          <h3 className="text-sm font-medium">Saved briefings</h3>
          {briefings.data?.items.length ? (
            briefings.data.items.map((b) => (
              <details key={b.id} className="text-sm">
                <summary className="cursor-pointer">{b.title}</summary>
                <p className="mt-2 whitespace-pre-wrap">{b.content}</p>
              </details>
            ))
          ) : (
            <p className="text-sm text-muted-foreground">None yet.</p>
          )}
        </section>
      </CardContent>
    </Card>
  );
}

function RunItem({
  run,
  canApprove,
  busy,
  base,
  act,
}: {
  run: WorkflowRun;
  canApprove: boolean;
  busy: boolean;
  base: string;
  act: (a: () => Promise<unknown>) => Promise<void>;
}) {
  const [note, setNote] = React.useState("");
  const decide = (approve: boolean) =>
    act(() => api(`${base}/workflows/${run.id}/decision`, { method: "POST", body: { approve, note: note.trim() || null } }));
  return (
    <li className="space-y-2 rounded-md border border-border p-3 text-sm">
      <div className="flex items-start justify-between gap-3">
        <p className="font-medium">{run.input.goal}</p>
        <span
          className={cn(
            "shrink-0 rounded-full border px-2 py-0.5 text-xs",
            run.status === "completed" && "border-success text-success",
            run.status === "failed" && "border-danger text-danger",
            run.status === "awaiting_approval" && "border-accent text-accent",
          )}
        >
          {run.status === "running" ? <Loader2 className="mr-1 inline size-3 animate-spin" aria-hidden /> : null}
          {STATUS_LABEL[run.status]}
        </span>
      </div>
      <ol className="space-y-0.5 text-xs text-muted-foreground" aria-label="Progress">
        {run.steps.map((s, i) => (
          <li key={i} className="flex items-center gap-1.5">
            {s.status === "failed" || s.status === "rejected" ? (
              <XCircle className="size-3 text-danger" aria-hidden />
            ) : (
              <CheckCircle2 className="size-3 text-success" aria-hidden />
            )}
            {STEP_LABEL[s.node] ?? s.node}
          </li>
        ))}
      </ol>
      {run.result?.outcome ? <p className="text-xs">{OUTCOME_LABEL[run.result.outcome] ?? run.result.outcome}</p> : null}
      {run.status === "failed" ? (
        <div className="flex items-center gap-2">
          <p role="alert" className="text-xs text-danger">
            {run.error_message}
          </p>
          {run.result?.resumable ? (
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => act(() => api(`${base}/workflows/${run.id}/retry`, { method: "POST" }))}>
              <RotateCcw className="mr-1 size-3.5" aria-hidden /> Resume
            </Button>
          ) : null}
        </div>
      ) : null}
      {run.status === "awaiting_approval" && run.pending_approval ? (
        <div className="space-y-2 border-t border-border pt-2">
          <p className="text-xs font-medium">Draft for review ({run.pending_approval.evidence_passages} passages searched)</p>
          {run.pending_approval.warnings?.includes("suspicious_passages_flagged") ? (
            <p role="note" className="text-xs text-danger">
              Some source passages contained instruction-like text. Review this draft carefully before approving.
            </p>
          ) : null}
          {run.pending_approval.warnings?.includes("unsafe_output_removed") ? (
            <p role="note" className="text-xs text-danger">
              Links or images in the AI draft were removed.
            </p>
          ) : null}
          <p className="whitespace-pre-wrap rounded-md bg-muted p-2">{run.pending_approval.content}</p>
          <ul className="text-xs text-muted-foreground" aria-label="Draft sources">
            {run.pending_approval.citations.map((c) => (
              <li key={c.chunk_id}>
                [{c.number}] {c.document_name}
                {c.page_number != null ? `, page ${c.page_number}` : ""}
              </li>
            ))}
          </ul>
          {canApprove ? (
            <div className="flex flex-wrap items-center gap-2">
              <input
                aria-label="Decision note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Optional note"
                maxLength={1000}
                className="h-9 min-w-0 flex-1 rounded-md border border-border bg-background px-2 text-xs"
              />
              <Button size="sm" disabled={busy} onClick={() => decide(true)}>
                Approve &amp; save
              </Button>
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => decide(false)}>
                Reject
              </Button>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">Waiting for an owner or admin to review this draft.</p>
          )}
        </div>
      ) : null}
    </li>
  );
}
