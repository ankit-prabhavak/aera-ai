"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, ShieldOff, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import * as React from "react";
import { useForm } from "react-hook-form";

import { useAuth } from "@/components/auth-provider";
import { SecurityPolicyCard } from "@/components/security-policy-card";
import { Button, buttonVariants } from "@/components/ui/button";
import { AnalyticsPanel } from "@/components/analytics-panel";
import { AnalysisPanel } from "@/components/analysis-panel";
import { ChatPanel } from "@/components/chat-panel";
import { WorkflowsPanel } from "@/components/workflows-panel";
import { DocumentsPanel } from "@/components/documents-panel";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { useResource } from "@/hooks/use-resource";
import { api, ApiError } from "@/lib/api";
import { addMemberSchema, type AddMemberValues } from "@/lib/schemas";
import type { Invitation, Member, Page, Role, Workspace } from "@/lib/types";

const ASSIGNABLE: Role[] = ["admin", "member", "viewer"];

export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const ws = useResource(() => api<Workspace>(`/workspaces/${id}`), `ws-${id}`);
  const members = useResource(() => api<Page<Member>>(`/workspaces/${id}/members?limit=100`), `members-${id}`);
  const [actionError, setActionError] = React.useState<string | null>(null);
  const [inviteNote, setInviteNote] = React.useState<string | null>(null);

  const myRole = ws.data?.my_role;
  const canManage = myRole === "owner" || myRole === "admin";
  const invites = useResource(
    () => (canManage ? api<Page<Invitation>>(`/workspaces/${id}/invitations?limit=100`) : Promise.resolve(null)),
    `invites-${id}-${ws.data?.my_role ?? "none"}`,
  );
  const assignable: Role[] = myRole === "owner" ? ["owner", ...ASSIGNABLE] : ASSIGNABLE;

  const {
    register,
    handleSubmit,
    reset,
    getValues,
    trigger,
    formState: { errors, isSubmitting },
  } = useForm<AddMemberValues>({ resolver: zodResolver(addMemberSchema), defaultValues: { role: "member" } });

  async function run(action: () => Promise<unknown>) {
    setActionError(null);
    try {
      await action();
      members.reload();
      invites.reload();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Action failed");
    }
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

  return (
    <div className="space-y-6">
      <Link href="/dashboard" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" aria-hidden /> Dashboard
      </Link>
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{ws.data?.name ?? "Workspace"}</h1>
        <p className="text-sm text-muted-foreground">
          {ws.data?.description ?? "No description"} · your role: {myRole ?? "..."}
        </p>
      </div>

      {myRole ? <ChatPanel workspaceId={id} role={myRole} /> : null}

      {myRole && myRole !== "viewer" ? <AnalysisPanel workspaceId={id} /> : null}

      {myRole ? <WorkflowsPanel workspaceId={id} role={myRole} /> : null}

      {canManage ? <AnalyticsPanel workspaceId={id} /> : null}

      {myRole === "owner" ? (
        <SecurityPolicyCard workspaceId={id} requireMfa={ws.data?.require_mfa ?? false} onChanged={ws.reload} />
      ) : null}

      {myRole ? <DocumentsPanel workspaceId={id} role={myRole} /> : null}

      <Card>
        <CardHeader>
          <CardTitle>Members</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {actionError ? (
            <p role="alert" className="text-sm text-danger">
              {actionError}
            </p>
          ) : null}
          {members.error ? (
            <p role="alert" className="text-sm text-danger">
              {members.error}
            </p>
          ) : null}
          <ul className="divide-y divide-border">
            {members.data?.items.map((m) => {
              const isSelf = m.user_id === user?.id;
              const locked = !canManage || (m.role === "owner" && myRole !== "owner");
              return (
                <li key={m.user_id} className="flex items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">
                      {m.full_name} {isSelf ? <span className="text-muted-foreground">(you)</span> : null}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">{m.email}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    {locked ? (
                      <span className="rounded-full border border-border px-2 py-0.5 text-xs">{m.role}</span>
                    ) : (
                      <select
                        aria-label={`Role for ${m.email}`}
                        className="h-8 rounded-md border border-border bg-background px-2 text-sm"
                        value={m.role}
                        onChange={(e) =>
                          run(() => api(`/workspaces/${id}/members/${m.user_id}`, { method: "PATCH", body: { role: e.target.value } }))
                        }
                      >
                        {assignable.map((r) => (
                          <option key={r} value={r}>
                            {r}
                          </option>
                        ))}
                      </select>
                    )}
                    {myRole === "owner" && !isSelf && m.mfa_enabled ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label={`Reset two-factor authentication for ${m.email}`}
                        title="Reset two-factor authentication"
                        onClick={() => {
                          if (
                            window.confirm(
                              `Reset two-factor authentication for ${m.email}? They will be signed out everywhere and can sign in with their password alone until they enrol again.`,
                            )
                          ) {
                            void run(() => api(`/workspaces/${id}/members/${m.user_id}/mfa-reset`, { method: "POST" }));
                          }
                        }}
                      >
                        <ShieldOff className="size-4" aria-hidden />
                      </Button>
                    ) : null}
                    {!locked ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label={`Remove ${m.email}`}
                        onClick={() => run(() => api(`/workspaces/${id}/members/${m.user_id}`, { method: "DELETE" }))}
                      >
                        <Trash2 className="size-4" aria-hidden />
                      </Button>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>

          {canManage ? (
            <form
              onSubmit={handleSubmit((values) =>
                run(async () => {
                  await api(`/workspaces/${id}/members`, { method: "POST", body: values });
                  reset({ email: "", role: "member" });
                }),
              )}
              className="flex flex-wrap items-end gap-3 border-t border-border pt-4"
              noValidate
            >
              <div className="min-w-56 flex-1">
                <Field label="Add by email" type="email" error={errors.email?.message} {...register("email")} />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="new-role" className="text-sm font-medium">
                  Role
                </label>
                <select id="new-role" className="h-10 rounded-md border border-border bg-background px-3 text-sm" {...register("role")}>
                  {ASSIGNABLE.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </div>
              <Button type="submit" disabled={isSubmitting}>
                Add member
              </Button>
              <Button
                type="button"
                variant="outline"
                disabled={isSubmitting}
                onClick={async () => {
                  if (!(await trigger("email"))) return;
                  const { email, role } = getValues();
                  setInviteNote(null);
                  await run(async () => {
                    await api(`/workspaces/${id}/invitations`, { method: "POST", body: { email, role } });
                    setInviteNote(`Invitation sent to ${email}.`);
                    reset({ email: "", role: "member" });
                  });
                }}
              >
                Invite by email
              </Button>
            </form>
          ) : null}
          {inviteNote ? (
            <p role="status" className="text-sm">
              {inviteNote}
            </p>
          ) : null}
          {canManage ? (
            <p className="text-xs text-muted-foreground">
              Add by email works for people who already have an AERA account; otherwise send an invitation, which they
              accept after signing in with that address.
            </p>
          ) : null}
          {canManage && invites.data && invites.data.items.length > 0 ? (
            <div className="space-y-2 border-t border-border pt-4">
              <h3 className="text-sm font-medium">Pending invitations</h3>
              <ul className="divide-y divide-border">
                {invites.data.items.map((inv) => (
                  <li key={inv.id} className="flex items-center justify-between gap-3 py-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm">{inv.email}</p>
                      <p className="text-xs text-muted-foreground">
                        {inv.role} · expires {new Date(inv.expires_at).toLocaleDateString()}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Revoke invitation for ${inv.email}`}
                      onClick={() => run(() => api(`/workspaces/${id}/invitations/${inv.id}`, { method: "DELETE" }))}
                    >
                      <Trash2 className="size-4" aria-hidden />
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
