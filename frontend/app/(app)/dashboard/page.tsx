"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import * as React from "react";
import { useForm } from "react-hook-form";

import { useAuth } from "@/components/auth-provider";
import { MfaSettings } from "@/components/mfa-settings";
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

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Welcome, {user?.full_name}</h1>
        <p className="text-sm text-muted-foreground">
          {user?.organizations.map((o) => `${o.name} (${o.role})`).join(" · ")}
        </p>
      </div>

      <section className="space-y-3" aria-labelledby="workspaces-heading">
        <h2 id="workspaces-heading" className="text-lg font-semibold">
          Workspaces
        </h2>
        {loading && !data ? <p className="text-sm text-muted-foreground">Loading workspaces...</p> : null}
        {error ? (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {data?.items.map((ws) => (
            <Link key={ws.id} href={`/workspaces/${ws.id}`} className="block">
              <Card className="transition-colors hover:border-accent">
                <CardHeader>
                  <CardTitle>{ws.name}</CardTitle>
                </CardHeader>
                <CardContent className="text-sm text-muted-foreground">
                  {ws.description ?? "No description"}
                  <div className="mt-3 inline-block rounded-full border border-border px-2 py-0.5 text-xs">{ws.my_role}</div>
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

      <p className="text-sm text-muted-foreground">
        Document upload, search and the AI assistant arrive in the next development phases. Usage and analytics panels will
        appear here once there is real data to show.
      </p>
      <MfaSettings />
    </div>
  );
}
