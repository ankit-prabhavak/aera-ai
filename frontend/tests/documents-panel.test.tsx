import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DocumentsPanel } from "@/components/documents-panel";
import { ApiError } from "@/lib/api";
import type { DocumentItem } from "@/lib/types";

const apiMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), api: (...a: unknown[]) => apiMock(...a) }));

const doc = (over: Partial<DocumentItem>): DocumentItem => ({
  id: "d1",
  workspace_id: "w1",
  filename: "handbook.pdf",
  file_type: "pdf",
  size_bytes: 2048,
  version: 1,
  status: "indexed",
  error: null,
  attempts: 1,
  page_count: 3,
  chunk_count: 12,
  uploaded_by: "u1",
  created_at: "2026-01-01T00:00:00Z",
  indexed_at: "2026-01-01T00:01:00Z",
  ...over,
});
const page = (items: DocumentItem[]) => ({ items, total: items.length, limit: 100, offset: 0 });

describe("DocumentsPanel", () => {
  beforeEach(() => {
    // Block body on purpose: returning the mock would make Vitest call it as a cleanup hook.
    apiMock.mockReset();
  });

  it("lists documents with status and index details", async () => {
    apiMock.mockResolvedValue(page([doc({}), doc({ id: "d2", filename: "notes.txt", file_type: "txt", status: "processing", chunk_count: 0, page_count: null })]));
    render(<DocumentsPanel workspaceId="w1" role="admin" />);
    expect(await screen.findByText("handbook.pdf")).toBeInTheDocument();
    expect(screen.getByText(/12 passages · 3 pages/)).toBeInTheDocument();
    expect(screen.getByText("processing")).toBeInTheDocument();
  });

  it("shows the failure reason and lets an admin retry", async () => {
    apiMock.mockResolvedValue(page([doc({ status: "failed", error: "The PDF is password protected" })]));
    render(<DocumentsPanel workspaceId="w1" role="owner" />);
    expect(await screen.findByText("The PDF is password protected")).toBeInTheDocument();
    apiMock.mockClear();
    apiMock.mockResolvedValue(page([]));
    await userEvent.click(screen.getByRole("button", { name: "Retry handbook.pdf" }));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/documents/d1/retry", { method: "POST" }),
    );
  });

  it("hides upload, retry and delete controls from viewers and members", async () => {
    apiMock.mockResolvedValue(page([doc({ status: "failed", error: "boom" })]));
    for (const role of ["viewer", "member"] as const) {
      const { unmount } = render(<DocumentsPanel workspaceId="w1" role={role} />);
      expect(await screen.findByText("handbook.pdf")).toBeInTheDocument();
      expect(screen.queryByText("Upload documents")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /Retry|Delete/ })).not.toBeInTheDocument();
      unmount();
    }
  });

  it("rejects an unsupported file locally without calling the API", async () => {
    apiMock.mockResolvedValue(page([]));
    render(<DocumentsPanel workspaceId="w1" role="admin" />);
    await screen.findByText(/No documents yet/);
    apiMock.mockClear();
    const input = document.getElementById("doc-upload") as HTMLInputElement;
    await userEvent.upload(input, new File(["MZ"], "virus.exe"), { applyAccept: false });
    expect(await screen.findByRole("alert")).toHaveTextContent("virus.exe: unsupported type");
    expect(apiMock.mock.calls.filter(([, o]) => o?.method === "POST")).toHaveLength(0);
  });

  it("uploads valid files as multipart and surfaces server errors per file", async () => {
    apiMock.mockImplementation(async (path: string, opts?: { method?: string; body?: FormData }) => {
      if (opts?.method === "POST") {
        const name = (opts.body!.get("file") as File).name;
        if (name === "dup.txt") throw new ApiError(409, "conflict", "This file has already been uploaded to this workspace");
        return doc({ id: "new" });
      }
      return page([]);
    });
    render(<DocumentsPanel workspaceId="w1" role="admin" />);
    await screen.findByText(/No documents yet/);
    const input = document.getElementById("doc-upload") as HTMLInputElement;
    await userEvent.upload(input, [new File(["hello world"], "ok.txt", { type: "text/plain" }), new File(["hello world"], "dup.txt", { type: "text/plain" })]);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/dup.txt: This file has already been uploaded/)).toBeInTheDocument();
    const posts = apiMock.mock.calls.filter(([, o]) => o?.method === "POST");
    expect(posts).toHaveLength(2);
    expect(posts[0][0]).toBe("/workspaces/w1/documents");
    expect(posts[0][1].body).toBeInstanceOf(FormData);
  });

  it("shows a load error", async () => {
    apiMock.mockRejectedValue(new ApiError(500, "internal_error", "An unexpected error occurred"));
    render(<DocumentsPanel workspaceId="w1" role="admin" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("An unexpected error occurred");
  });
});
