"use client";

import { Download, FileText, Loader2 } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useResource } from "@/hooks/use-resource";
import { api, ApiError, apiDownload } from "@/lib/api";
import type { Analysis, AnalysisListItem, DocumentItem, Page } from "@/lib/types";

type Tool = "summary" | "comparison" | "extraction";
type FieldType = "string" | "number" | "date" | "boolean" | "list";
interface FieldRow {
  name: string;
  type: FieldType;
  description: string;
}

const WARNING: Record<string, string> = {
  invalid_citations_removed: "Some source references did not match any passage and were removed.",
  no_citations: "No source was cited, so this could not be verified against the document.",
  document_sampled: "The document was very long, so passages were sampled rather than read in full.",
  unsupported_claims_removed: "Claims without a supporting source were removed.",
  summary_removed_no_sources: "The overall summary was removed because it cited no source.",
  no_verifiable_comparison: "Nothing in the comparison could be verified against the sources.",
  suspicious_passages_flagged: "Some source passages contained instruction-like text; it was treated as data only.",
  unsafe_output_removed: "Links, images or internal instructions in the AI output were removed.",
  unverified_values_withheld: "Some values were withheld because their quote was not found in the source.",
};
const STATUS: Record<string, string> = {
  found: "Found",
  not_found: "Not in document",
  unverified: "Withheld: quote not verified",
  invalid_type: "Withheld: wrong type",
};
const selectClass = "h-10 w-full rounded-md border border-border bg-background px-2 text-sm";
const inputClass = "h-10 min-w-0 rounded-md border border-border bg-background px-3 text-sm";

export function AnalysisPanel({ workspaceId }: { workspaceId: string }) {
  const base = `/workspaces/${workspaceId}`;
  const docs = useResource(() => api<Page<DocumentItem>>(`${base}/documents?limit=100`), `adocs-${workspaceId}`);
  const history = useResource(() => api<Page<AnalysisListItem>>(`${base}/analyses?limit=20`), `ahist-${workspaceId}`);
  const ready = (docs.data?.items ?? []).filter((d) => d.status === "indexed");

  const [tool, setTool] = React.useState<Tool>("summary");
  const [docA, setDocA] = React.useState("");
  const [docB, setDocB] = React.useState("");
  const [focus, setFocus] = React.useState("");
  const [fields, setFields] = React.useState<FieldRow[]>([{ name: "", type: "string", description: "" }]);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<Analysis | null>(null);
  const [selected, setSelected] = React.useState<string[]>([]);
  const [reportTitle, setReportTitle] = React.useState("");

  async function run(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const f = focus.trim() || null;
      let out: Analysis;
      if (tool === "summary") out = await api(`${base}/analyses/summarize`, { method: "POST", body: { document_id: docA, focus: f } });
      else if (tool === "comparison")
        out = await api(`${base}/analyses/compare`, { method: "POST", body: { document_ids: [docA, docB], focus: f } });
      else
        out = await api(`${base}/analyses/extract`, {
          method: "POST",
          body: { document_id: docA, fields: fields.filter((r) => r.name).map((r) => ({ ...r, name: r.name.trim() })) },
        });
      setResult(out);
      history.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The analysis failed.");
    }
    setBusy(false);
  }

  async function download(id: string, format: "md" | "docx") {
    setError(null);
    try {
      const { blob, filename } = await apiDownload(`${base}/analyses/${id}/export?format=${format}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Download failed.");
    }
  }

  async function makeReport() {
    setError(null);
    try {
      const rep = await api<Analysis>(`${base}/reports`, { method: "POST", body: { title: reportTitle.trim(), analysis_ids: selected } });
      setSelected([]);
      setReportTitle("");
      setResult(rep);
      history.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create the report.");
    }
  }

  const valid =
    tool === "summary"
      ? !!docA
      : tool === "comparison"
        ? !!docA && !!docB && docA !== docB
        : !!docA && fields.some((r) => r.name.trim());

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <FileText className="size-4" aria-hidden /> Analyze documents
        </CardTitle>
        <p className="text-sm text-muted-foreground">
          Summaries, comparisons and field extraction. Every statement is checked against the document text; unsupported ones are removed.
        </p>
      </CardHeader>
      <CardContent className="space-y-5">
        <div role="tablist" aria-label="Analysis type" className="flex gap-1">
          {(["summary", "comparison", "extraction"] as const).map((t) => (
            <Button key={t} role="tab" aria-selected={tool === t} size="sm" variant={tool === t ? "primary" : "ghost"} onClick={() => setTool(t)}>
              {t === "summary" ? "Summarize" : t === "comparison" ? "Compare" : "Extract"}
            </Button>
          ))}
        </div>

        {ready.length === 0 ? (
          <p className="text-sm text-muted-foreground">Upload a document and wait for it to finish processing first.</p>
        ) : (
          <form onSubmit={run} className="space-y-3">
            <label className="block text-sm">
              {tool === "comparison" ? "First document" : "Document"}
              <select className={selectClass} value={docA} onChange={(e) => setDocA(e.target.value)}>
                <option value="">Choose…</option>
                {ready.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.filename}
                  </option>
                ))}
              </select>
            </label>
            {tool === "comparison" ? (
              <label className="block text-sm">
                Second document
                <select className={selectClass} value={docB} onChange={(e) => setDocB(e.target.value)}>
                  <option value="">Choose…</option>
                  {ready.filter((d) => d.id !== docA).map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.filename}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            {tool !== "extraction" ? (
              <label className="block text-sm">
                Focus (optional)
                <input className={`${inputClass} w-full`} value={focus} onChange={(e) => setFocus(e.target.value)} maxLength={300} />
              </label>
            ) : (
              <fieldset className="space-y-2">
                <legend className="text-sm">Fields to extract</legend>
                {fields.map((row, i) => (
                  <div key={i} className="flex flex-wrap gap-2">
                    <input aria-label={`Field ${i + 1} name`} placeholder="monthly_rent" className={`${inputClass} w-40`} value={row.name}
                      onChange={(e) => setFields(fields.map((r, j) => (j === i ? { ...r, name: e.target.value } : r)))} />
                    <select aria-label={`Field ${i + 1} type`} className={`${selectClass} w-28`} value={row.type}
                      onChange={(e) => setFields(fields.map((r, j) => (j === i ? { ...r, type: e.target.value as FieldType } : r)))}>
                      {["string", "number", "date", "boolean", "list"].map((t) => (
                        <option key={t}>{t}</option>
                      ))}
                    </select>
                    <input aria-label={`Field ${i + 1} description`} placeholder="What to look for" className={`${inputClass} flex-1`} value={row.description}
                      onChange={(e) => setFields(fields.map((r, j) => (j === i ? { ...r, description: e.target.value } : r)))} />
                  </div>
                ))}
                {fields.length < 20 ? (
                  <Button type="button" size="sm" variant="ghost" onClick={() => setFields([...fields, { name: "", type: "string", description: "" }])}>
                    Add field
                  </Button>
                ) : null}
              </fieldset>
            )}
            <Button type="submit" disabled={busy || !valid}>
              {busy ? <Loader2 className="mr-2 size-4 animate-spin" aria-hidden /> : null}
              Run
            </Button>
          </form>
        )}

        {error ? (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        ) : null}
        {result ? <ResultView result={result} onDownload={download} /> : null}

        <section aria-label="History" className="space-y-2 border-t border-border pt-4">
          <h3 className="text-sm font-medium">History &amp; reports</h3>
          {history.data?.items.length ? (
            <ul className="space-y-1.5 text-sm">
              {history.data.items.map((a) => (
                <li key={a.id} className="flex items-center gap-2">
                  {a.kind !== "report" ? (
                    <input type="checkbox" aria-label={`Include ${a.title} in report`} checked={selected.includes(a.id)}
                      onChange={(e) => setSelected(e.target.checked ? [...selected, a.id] : selected.filter((x) => x !== a.id))} />
                  ) : (
                    <span className="w-4" />
                  )}
                  <button type="button" className="flex-1 truncate text-left hover:underline" onClick={async () => setResult(await api<Analysis>(`${base}/analyses/${a.id}`))}>
                    {a.title}
                  </button>
                  <Button size="sm" variant="ghost" aria-label={`Download ${a.title} as Word`} onClick={() => download(a.id, "docx")}>
                    <Download className="size-3.5" aria-hidden />
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">Nothing yet.</p>
          )}
          {selected.length > 0 ? (
            <div className="flex gap-2">
              <input aria-label="Report title" placeholder="Report title" className={`${inputClass} flex-1`} value={reportTitle} onChange={(e) => setReportTitle(e.target.value)} maxLength={200} />
              <Button size="sm" disabled={!reportTitle.trim()} onClick={makeReport}>
                Create report ({selected.length})
              </Button>
            </div>
          ) : null}
        </section>
      </CardContent>
    </Card>
  );
}

function Refs({ numbers }: { numbers: number[] }) {
  return numbers.length ? <span className="text-muted-foreground"> {numbers.map((n) => `[${n}]`).join("")}</span> : null;
}

function ResultView({ result, onDownload }: { result: Analysis; onDownload: (id: string, f: "md" | "docx") => void }) {
  const o = result.output;
  const notes = (result.meta.warnings ?? []).map((w) => WARNING[w]).filter(Boolean);
  const partial = (result.meta.coverage ?? []).filter((c) => c.chunks_used < c.chunks_total);
  return (
    <section aria-label="Result" className="space-y-3 rounded-md border border-border p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <h3 className="font-medium">{result.title}</h3>
        <span className="flex gap-1">
          <Button size="sm" variant="ghost" onClick={() => onDownload(result.id, "md")}>
            Markdown
          </Button>
          <Button size="sm" variant="ghost" onClick={() => onDownload(result.id, "docx")}>
            Word
          </Button>
        </span>
      </div>
      {result.kind === "summary" ? <p className="whitespace-pre-wrap">{o.summary}</p> : null}
      {result.kind === "comparison" ? (
        <div className="space-y-3">
          {o.summary ? (
            <p>
              {o.summary}
              <Refs numbers={o.summary_sources} />
            </p>
          ) : null}
          {o.similarities.length ? (
            <ul className="list-disc pl-5">
              {o.similarities.map((s: { text: string; sources: number[] }, i: number) => (
                <li key={i}>
                  {s.text}
                  <Refs numbers={s.sources} />
                </li>
              ))}
            </ul>
          ) : null}
          {o.differences.map((d: { aspect: string; positions: { document: string; position: string; sources: number[] }[] }) => (
            <table key={d.aspect} className="w-full border-collapse text-xs">
              <caption className="pb-1 text-left font-medium">{d.aspect}</caption>
              <tbody>
                {d.positions.map((p) => (
                  <tr key={p.document} className="border-t border-border">
                    <th className="w-1/3 py-1 pr-2 text-left font-normal">{p.document}</th>
                    <td className="py-1">
                      {p.position}
                      <Refs numbers={p.sources} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
        </div>
      ) : null}
      {result.kind === "extraction" ? (
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="text-left">
              <th>Field</th>
              <th>Value</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {o.fields.map((f: { name: string; value: unknown; status: string; quote: string | null; source: number | null }) => (
              <tr key={f.name} className="border-t border-border align-top">
                <td className="py-1 pr-2 font-medium">{f.name}</td>
                <td className="py-1 pr-2">
                  {f.value == null ? "—" : Array.isArray(f.value) ? f.value.join(", ") : String(f.value)}
                  {f.quote ? <blockquote className="text-muted-foreground">“{f.quote}” [{f.source}]</blockquote> : null}
                </td>
                <td className="py-1">{STATUS[f.status] ?? f.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {result.kind === "report" ? <p>{o.sections.length} sections. Use the download buttons to export this report.</p> : null}
      {notes.map((n) => (
        <p key={n} className="text-xs text-muted-foreground">
          {n}
        </p>
      ))}
      {partial.map((c) => (
        <p key={c.document} className="text-xs text-muted-foreground">
          {c.document}: used {c.chunks_used} of {c.chunks_total} passages.
        </p>
      ))}
      {result.citations.length ? (
        <ol className="space-y-1 border-t border-border pt-2" aria-label="Sources">
          {result.citations.map((c) => (
            <li key={c.chunk_id} className="text-xs">
              <details>
                <summary className="cursor-pointer">
                  [{c.number}] {c.document_name}
                  {c.page_number != null ? `, page ${c.page_number}` : ""}
                </summary>
                <blockquote className="mt-1 border-l-2 border-border pl-2 text-muted-foreground">{c.excerpt}</blockquote>
              </details>
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}
