"use client";

import { FileText, RotateCcw, Trash2, Upload } from "lucide-react";
import * as React from "react";

import { useConfirm } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useResource } from "@/hooks/use-resource";
import { api, ApiError } from "@/lib/api";
import type { DocumentItem, DocumentStatus, Page, Role } from "@/lib/types";
import { cn } from "@/lib/utils";
import { formatBytes, validateFile } from "@/lib/uploads";

const POLL_MS = 3000;
const STATUS_STYLE: Record<DocumentStatus, string> = {
  uploaded: "border-border text-muted-foreground",
  processing: "border-accent text-accent",
  indexed: "border-success text-success",
  failed: "border-danger text-danger",
};

export function DocumentsPanel({ workspaceId, role }: { workspaceId: string; role: Role }) {
  const canManage = role === "owner" || role === "admin";
  const { confirm, dialog } = useConfirm();
  const [status, setStatus] = React.useState<DocumentStatus | "">("");
  const [query, setQuery] = React.useState("");
  const [messages, setMessages] = React.useState<string[]>([]);
  const [busy, setBusy] = React.useState(false);
  const inputRef = React.useRef<HTMLInputElement>(null);

  const params = new URLSearchParams({ limit: "100" });
  if (status) params.set("status", status);
  if (query.trim()) params.set("q", query.trim());
  const base = `/workspaces/${workspaceId}/documents`;
  const docs = useResource(() => api<Page<DocumentItem>>(`${base}?${params}`), `docs-${workspaceId}-${status}-${query}`);

  // Keep the list fresh while anything is still being indexed.
  const pending = docs.data?.items.some((d) => d.status === "uploaded" || d.status === "processing") ?? false;
  const { reload } = docs;
  React.useEffect(() => {
    if (!pending) return;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [pending, reload]);

  async function onFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    setBusy(true);
    const problems: string[] = [];
    for (const file of Array.from(files)) {
      const invalid = validateFile(file);
      if (invalid) {
        problems.push(invalid);
        continue;
      }
      const form = new FormData();
      form.append("file", file);
      try {
        await api<DocumentItem>(base, { method: "POST", body: form });
      } catch (err) {
        problems.push(`${file.name}: ${err instanceof ApiError ? err.message : "upload failed"}`);
      }
    }
    setMessages(problems);
    setBusy(false);
    if (inputRef.current) inputRef.current.value = "";
    reload();
  }

  async function act(action: () => Promise<unknown>, failure: string) {
    setMessages([]);
    try {
      await action();
    } catch (err) {
      setMessages([err instanceof ApiError ? err.message : failure]);
    }
    reload();
  }

  return (
    <Card>
      {dialog}
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle>Documents</CardTitle>
        {canManage ? (
          <div>
            <input
              ref={inputRef}
              id="doc-upload"
              type="file"
              multiple
              accept=".pdf,.docx,.txt,.md,.csv"
              className="sr-only"
              onChange={(e) => onFiles(e.target.files)}
              disabled={busy}
            />
            <label
              htmlFor="doc-upload"
              className={cn(
                "inline-flex h-9 cursor-pointer items-center gap-2 rounded-md bg-accent px-3 text-sm font-medium text-accent-foreground hover:opacity-90",
                busy && "pointer-events-none opacity-50",
              )}
            >
              <Upload className="size-4" aria-hidden />
              {busy ? "Uploading..." : "Upload documents"}
            </label>
          </div>
        ) : null}
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap gap-3">
          <input
            aria-label="Search by filename"
            placeholder="Search by filename"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="h-9 min-w-48 flex-1 rounded-md border border-border bg-background px-3 text-sm"
          />
          <select
            aria-label="Filter by status"
            value={status}
            onChange={(e) => setStatus(e.target.value as DocumentStatus | "")}
            className="h-9 rounded-md border border-border bg-background px-2 text-sm"
          >
            <option value="">All statuses</option>
            <option value="uploaded">Uploaded</option>
            <option value="processing">Processing</option>
            <option value="indexed">Indexed</option>
            <option value="failed">Failed</option>
          </select>
        </div>

        {messages.length > 0 ? (
          <ul role="alert" className="space-y-1 text-sm text-danger">
            {messages.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        ) : null}
        {docs.error ? (
          <p role="alert" className="text-sm text-danger">
            {docs.error}
          </p>
        ) : null}
        {!docs.error && !docs.loading && docs.data?.items.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {status || query
              ? "No documents match your filters."
              : canManage
                ? "No documents yet. Upload PDF, DOCX, TXT, Markdown or CSV files (up to 20 MB each)."
                : "No documents have been added to this workspace yet."}
          </p>
        ) : null}

        <ul className="divide-y divide-border">
          {docs.data?.items.map((d) => (
            <li key={d.id} className="flex items-start justify-between gap-3 py-3">
              <div className="flex min-w-0 items-start gap-3">
                <FileText className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{d.filename}</p>
                  <p className="text-xs text-muted-foreground">
                    {d.file_type.toUpperCase()} · {formatBytes(d.size_bytes)}
                    {d.status === "indexed"
                      ? ` · ${d.chunk_count} passages${d.page_count ? ` · ${d.page_count} pages` : ""}`
                      : ""}
                  </p>
                  {d.error ? (
                    <p className={cn("mt-1 text-xs", d.status === "failed" ? "text-danger" : "text-muted-foreground")}>{d.error}</p>
                  ) : null}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                <span className={cn("rounded-full border px-2 py-0.5 text-xs", STATUS_STYLE[d.status])}>{d.status}</span>
                {canManage && d.status === "failed" ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`Retry ${d.filename}`}
                    onClick={() => act(() => api(`${base}/${d.id}/retry`, { method: "POST" }), "Retry failed")}
                  >
                    <RotateCcw className="size-4" aria-hidden />
                  </Button>
                ) : null}
                {canManage ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`Delete ${d.filename}`}
                    onClick={async () => {
                      const ok = await confirm({
                        title: "Delete this document?",
                        message: `"${d.filename}" and its indexed passages will be removed.`,
                        confirmLabel: "Delete",
                        danger: true,
                      });
                      if (ok) void act(() => api(`${base}/${d.id}`, { method: "DELETE" }), "Delete failed");
                    }}
                  >
                    <Trash2 className="size-4" aria-hidden />
                  </Button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
