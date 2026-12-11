"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import * as React from "react";

import { AnalysisPanel } from "@/components/analysis-panel";
import { AnalyticsPanel } from "@/components/analytics-panel";
import { ChatPanel } from "@/components/chat-panel";
import { DocumentsPanel } from "@/components/documents-panel";
import { MembersPanel } from "@/components/members-panel";
import { SecurityPolicyCard } from "@/components/security-policy-card";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { WorkflowsPanel } from "@/components/workflows-panel";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/lib/api";
import type { Workspace } from "@/lib/types";
import { cn } from "@/lib/utils";

type TabId = "chat" | "documents" | "analyze" | "briefs" | "analytics" | "team";

export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const ws = useResource(() => api<Workspace>(`/workspaces/${id}`), `ws-${id}`);
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const myRole = ws.data?.my_role;
  const canManage = myRole === "owner" || myRole === "admin";

  const tabs: { id: TabId; label: string }[] = [
    { id: "chat", label: "Chat" },
    { id: "documents", label: "Documents" },
    ...(myRole && myRole !== "viewer" ? [{ id: "analyze" as const, label: "Analyze" }] : []),
    { id: "briefs", label: "Briefs" },
    ...(canManage ? [{ id: "analytics" as const, label: "Analytics" }] : []),
    { id: "team", label: "Team" },
  ];
  const requested = search.get("tab");
  const active: TabId = tabs.some((t) => t.id === requested) ? (requested as TabId) : "chat";

  // Tabs mount on first visit and stay mounted, so a chat in progress survives a trip to Documents.
  const [visited, setVisited] = React.useState<TabId[]>([]);
  const seen = visited.includes(active) ? visited : [...visited, active];

  function select(tab: TabId) {
    setVisited(seen);
    router.replace(`${pathname}?tab=${tab}`, { scroll: false });
  }

  if (ws.error) {
    return (
      <div className="space-y-4">
        <Link href="/dashboard" className="text-sm text-accent hover:underline">
          Back to dashboard
        </Link>
        <p role="alert" className="text-danger">
          {ws.error}
        </p>
        {ws.errorCode === "mfa_required" ? (
          <Link href="/dashboard" className={buttonVariants({ size: "sm" })}>
            Set up two-factor authentication
          </Link>
        ) : null}
      </div>
    );
  }

  const panel = (tab: TabId, node: React.ReactNode) =>
    seen.includes(tab) ? (
      <div
        key={tab}
        id={`panel-${tab}`}
        role="tabpanel"
        aria-labelledby={`tab-${tab}`}
        hidden={active !== tab}
        className="space-y-6"
      >
        {node}
      </div>
    ) : null;

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <Link href="/dashboard" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" aria-hidden /> Dashboard
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-serif text-3xl font-medium tracking-tight">{ws.data?.name ?? "Workspace"}</h1>
          {myRole ? <Badge tone="accent">{myRole}</Badge> : null}
        </div>
        {ws.data?.description ? <p className="text-muted-foreground">{ws.data.description}</p> : null}
      </div>

      <div role="tablist" aria-label="Workspace sections" className="-mx-4 flex gap-1 overflow-x-auto overflow-y-hidden border-b border-border px-4 [scrollbar-width:none] sm:mx-0 sm:px-0 [&::-webkit-scrollbar]:hidden">
        {tabs.map((t) => (
          <button
            key={t.id}
            id={`tab-${t.id}`}
            role="tab"
            type="button"
            aria-selected={active === t.id}
            aria-controls={`panel-${t.id}`}
            onClick={() => select(t.id)}
            className={cn(
              "-mb-px shrink-0 border-b-2 px-4 py-2.5 text-sm transition-colors",
              active === t.id
                ? "border-accent font-medium text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {myRole ? (
        <>
          {panel("chat", <ChatPanel workspaceId={id} role={myRole} />)}
          {panel("documents", <DocumentsPanel workspaceId={id} role={myRole} />)}
          {myRole !== "viewer" ? panel("analyze", <AnalysisPanel workspaceId={id} />) : null}
          {panel("briefs", <WorkflowsPanel workspaceId={id} role={myRole} />)}
          {canManage ? panel("analytics", <AnalyticsPanel workspaceId={id} />) : null}
          {panel(
            "team",
            <>
              {myRole === "owner" ? (
                <SecurityPolicyCard workspaceId={id} requireMfa={ws.data?.require_mfa ?? false} onChanged={ws.reload} />
              ) : null}
              <MembersPanel workspaceId={id} myRole={myRole} />
            </>,
          )}
        </>
      ) : null}
    </div>
  );
}
