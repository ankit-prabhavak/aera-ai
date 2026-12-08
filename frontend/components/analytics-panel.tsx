"use client";

import * as React from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/lib/api";
import type { Analytics } from "@/lib/types";

const pct = (v: number | null) => (v === null ? "n/a" : `${Math.round(v * 100)}%`);
const ms = (v: number | null) => (v === null ? "n/a" : `${Math.round(v)} ms`);
const num = (v: number) => v.toLocaleString();

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-md border border-border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-xl font-semibold tabular-nums">{value}</p>
      {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  );
}

/** Admin-only workspace analytics. All figures are aggregates computed by the API; no content is shown. */
export function AnalyticsPanel({ workspaceId }: { workspaceId: string }) {
  const [days, setDays] = React.useState(30);
  const [table, setTable] = React.useState(false);
  const res = useResource(() => api<Analytics>(`/workspaces/${workspaceId}/analytics?days=${days}`), `an-${workspaceId}-${days}`);
  const d = res.data;
  const chartData = (d?.daily ?? []).map((p) => ({ ...p, label: p.date.slice(5) }));

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-3">
        <CardTitle>Analytics</CardTitle>
        <select
          aria-label="Time range"
          className="h-8 rounded-md border border-border bg-background px-2 text-sm"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
        >
          {[7, 30, 90].map((n) => (
            <option key={n} value={n}>
              Last {n} days
            </option>
          ))}
        </select>
      </CardHeader>
      <CardContent className="space-y-5">
        {res.error ? (
          <p role="alert" className="text-sm text-danger">
            {res.error}
          </p>
        ) : null}
        {!d && !res.error ? <p className="text-sm text-muted-foreground">Loading analytics...</p> : null}
        {d ? (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Stat label="Answers" value={num(d.quality.answers)} />
              <Stat label="Grounded" value={pct(d.quality.grounded_rate)} hint="answers with verified sources" />
              <Stat label="No evidence" value={pct(d.quality.no_evidence_rate)} hint="nothing relevant found" />
              <Stat label="Degraded" value={pct(d.quality.degraded_rate)} hint="AI unavailable" />
              <Stat label="Latency p50" value={ms(d.latency.p50_ms)} />
              <Stat label="Latency p95" value={ms(d.latency.p95_ms)} />
              <Stat label="Helpful / not" value={`${d.feedback.up} / ${d.feedback.down}`} />
              <Stat
                label="Tokens"
                value={num(d.usage_totals.prompt_tokens + d.usage_totals.completion_tokens)}
                hint={d.usage_totals.estimated_cost === null ? "cost not configured" : `est. cost ${d.usage_totals.estimated_cost}`}
              />
            </div>

            <section aria-labelledby="daily-title" className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 id="daily-title" className="text-sm font-medium">
                  Questions per day
                </h3>
                <button type="button" className="text-xs text-accent hover:underline" onClick={() => setTable((t) => !t)}>
                  {table ? "Show chart" : "Show table"}
                </button>
              </div>
              {table ? (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-muted-foreground">
                      <th className="py-1">Date</th>
                      <th className="py-1">Questions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.daily.map((p) => (
                      <tr key={p.date} className="border-t border-border">
                        <td className="py-1">{p.date}</td>
                        <td className="py-1 tabular-nums">{p.queries}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div className="h-48 w-full" role="img" aria-label={`Questions per day over the last ${d.window_days} days`}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData} margin={{ top: 4, right: 4, bottom: 0, left: -20 }}>
                      <CartesianGrid vertical={false} stroke="var(--border)" />
                      <XAxis dataKey="label" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} tickLine={false} axisLine={false} minTickGap={16} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} tickLine={false} axisLine={false} />
                      <Tooltip
                        cursor={{ fill: "var(--muted)" }}
                        contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
                        formatter={(v) => [String(v), "Questions"]}
                      />
                      <Bar dataKey="queries" fill="var(--accent)" radius={[4, 4, 0, 0]} maxBarSize={24} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>

            <section aria-labelledby="usage-title" className="space-y-2">
              <h3 id="usage-title" className="text-sm font-medium">
                Model usage
              </h3>
              {d.usage.length === 0 ? (
                <p className="text-sm text-muted-foreground">No model calls in this period.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-xs text-muted-foreground">
                        <th className="py-1 pr-3">Operation</th>
                        <th className="py-1 pr-3">Model</th>
                        <th className="py-1 pr-3">Calls</th>
                        <th className="py-1 pr-3">Failed</th>
                        <th className="py-1 pr-3">Tokens in / out</th>
                        <th className="py-1">Avg latency</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.usage.map((u) => (
                        <tr key={`${u.operation}-${u.model}`} className="border-t border-border">
                          <td className="py-1 pr-3">{u.operation}</td>
                          <td className="max-w-48 truncate py-1 pr-3">{u.model}</td>
                          <td className="py-1 pr-3 tabular-nums">{u.calls}</td>
                          <td className="py-1 pr-3 tabular-nums">{u.failures}</td>
                          <td className="py-1 pr-3 tabular-nums">
                            {num(u.prompt_tokens)} / {num(u.completion_tokens)}
                          </td>
                          <td className="py-1 tabular-nums">{ms(u.avg_latency_ms)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <p className="text-xs text-muted-foreground">
              Documents: {Object.entries(d.documents.by_status).map(([k, v]) => `${v} ${k}`).join(", ") || "none"}
              {Object.keys(d.workflows).length
                ? ` · Workflows: ${Object.entries(d.workflows).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ")}`
                : ""}
            </p>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
