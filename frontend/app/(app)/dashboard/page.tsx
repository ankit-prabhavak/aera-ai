"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Check, Circle, FileText } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { useForm } from "react-hook-form";

import { useAuth } from "@/components/auth-provider";
import { MfaSettings } from "@/components/mfa-settings";
import { SiteImage } from "@/components/site-image";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { useResource } from "@/hooks/use-resource";
import { api, ApiError } from "@/lib/api";
import { workspaceSchema, type WorkspaceValues } from "@/lib/schemas";
import type { Page, Workspace } from "@/lib/types";

export default function DashboardPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useResource(() => api<Page<Workspace>>("/workspaces?limit=100"), "workspaces");
  const [formError, setFormError] = React.useState<string | null>(null);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<WorkspaceValues>({ resolver: zodResolver(workspaceSchema) });

  const [docTotals, setDocTotals] = React.useState<Record<string, number>>({});
  React.useEffect(() => {
    let cancelled = false;
    for (const ws of data?.items ?? []) {
      api<Page<unknown>>(`/workspaces/${ws.id}/documents?limit=1`)
        .then((p) => {
          if (!cancelled) setDocTotals((prev) => ({ ...prev, [ws.id]: p.total }));
        })
        .catch(() => undefined); // a count that cannot load is simply not shown
    }
    return () => {
      cancelled = true;
    };
  }, [data]);

  const canCreate = user?.organizations.some((o) => o.role === "owner" || o.role === "admin") ?? false;
  const multiOrg = (user?.organizations.length ?? 0) > 1;

  async function onCreate(values: WorkspaceValues) {
    setFormError(null);
    try {
      const orgId = user?.organizations.find((o) => o.role === "owner" || o.role === "admin")?.organization_id;
      await api<Workspace>("/workspaces", {
        method: "POST",
        body: { name: values.name, description: values.description || null, organization_id: multiOrg ? orgId : undefined },
      });
      reset();
      reload();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Could not create workspace");
    }
  }

  const workspaces = data?.items ?? [];
  const hasDocuments = Object.values(docTotals).some((n) => n > 0);
  const steps = [
    { done: workspaces.length > 0, label: "Create a workspace", hint: "A workspace holds one set of documents and its members." },
    { done: hasDocuments, label: "Upload a document", hint: "Open a workspace and use the Documents tab." },
    { done: Boolean(user?.email_verified), label: "Verify your email", hint: "Needed for password recovery and invitations." },
    { done: Boolean(user?.mfa_enabled), label: "Turn on two-factor sign-in", hint: "See Account security below." },
  ];
  const remaining = steps.filter((st) => !st.done).length;

  return (
    <div className="space-y-10">
      <div className="space-y-1">
        <h1 className="font-serif text-3xl font-medium tracking-tight">Welcome back, {user?.full_name.split(" ")[0]}</h1>
        <p className="text-muted-foreground">
          {user?.organizations.map((o) => `${o.name} (${o.role})`).join(", ")}
        </p>
      </div>

      {remaining > 0 && !loading ? (
        <Card>
          <CardHeader>
            <CardTitle>Get set up</CardTitle>
            <p className="text-sm text-muted-foreground">
              {remaining} of {steps.length} steps left.
            </p>
          </CardHeader>
          <CardContent>
            <ul className="grid gap-3 sm:grid-cols-2">
              {steps.map((st) => (
                <li key={st.label} className="flex gap-3">
                  {st.done ? (
                    <Check className="mt-0.5 size-5 shrink-0 text-success" aria-label="Done" />
                  ) : (
                    <Circle className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-label="To do" />
                  )}
                  <div>
                    <p className={st.done ? "text-muted-foreground line-through" : "font-medium"}>{st.label}</p>
                    <p className="text-sm text-muted-foreground">{st.hint}</p>
                  </div>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}

      <section className="space-y-4" aria-labelledby="workspaces-heading">
        <h2 id="workspaces-heading" className="text-xl font-semibold">
          Workspaces
        </h2>
        {loading && !data ? <p className="text-sm text-muted-foreground">Loading workspaces...</p> : null}
        {error ? (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        ) : null}
        {data && workspaces.length === 0 ? (
          <div className="grid items-center gap-6 rounded-xl border border-dashed border-border p-6 md:grid-cols-2">
            <div className="space-y-2">
              <h3 className="font-serif text-2xl font-medium">No workspaces yet</h3>
              <p className="text-muted-foreground">
                {canCreate
                  ? "Create your first workspace below, then upload documents to start asking questions."
                  : "Ask an owner or admin of your organization to add you to a workspace."}
              </p>
            </div>
            <div className="aspect-[4/3]">
              <SiteImage name="dashboardEmpty" />
            </div>
          </div>
        ) : null}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {workspaces.map((ws) => (
            <Link key={ws.id} href={`/workspaces/${ws.id}`} className="group block">
              <Card className="h-full transition-colors group-hover:border-accent">
                <CardHeader>
                  <div className="flex items-start justify-between gap-2">
                    <CardTitle>{ws.name}</CardTitle>
                    <Badge tone="accent">{ws.my_role}</Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3 text-sm text-muted-foreground">
                  <p className="line-clamp-2">{ws.description ?? "No description"}</p>
                  {docTotals[ws.id] !== undefined ? (
                    <p className="flex items-center gap-1.5">
                      <FileText className="size-4" aria-hidden />
                      {docTotals[ws.id]} {docTotals[ws.id] === 1 ? "document" : "documents"}
                    </p>
                  ) : null}
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      </section>

      {canCreate ? (
        <Card className="max-w-md">
          <CardHeader>
            <CardTitle>New workspace</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit(onCreate)} className="space-y-3" noValidate>
              <Field label="Name" error={errors.name?.message} {...register("name")} />
              <Field label="Description (optional)" error={errors.description?.message} {...register("description")} />
              {formError ? (
                <p role="alert" className="text-sm text-danger">
                  {formError}
                </p>
              ) : null}
              <Button type="submit" disabled={isSubmitting}>
                {isSubmitting ? "Creating..." : "Create workspace"}
              </Button>
            </form>
          </CardContent>
        </Card>
      ) : null}

      <section className="space-y-4" aria-labelledby="security-heading">
        <h2 id="security-heading" className="text-xl font-semibold">
          Account security
        </h2>
        <MfaSettings />
      </section>
    </div>
  );
}
