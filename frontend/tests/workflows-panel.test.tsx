import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WorkflowsPanel } from "@/components/workflows-panel";
import type { WorkflowRun } from "@/lib/types";

const apiMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), api: (...a: unknown[]) => apiMock(...a) }));

const run = (over: Partial<WorkflowRun>): WorkflowRun => ({
  id: "r1",
  workflow_type: "research_brief",
  status: "completed",
  input: { goal: "Brief me on leave" },
  steps: [{ node: "plan", status: "completed", at: "", detail: {} }],
  pending_approval: null,
  result: null,
  error_code: null,
  error_message: null,
  resume_count: 0,
  user_id: "u1",
  created_at: "",
  updated_at: "",
  ...over,
});
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 20, offset: 0 });

function route(runs: WorkflowRun[]) {
  apiMock.mockImplementation(async (path: string) => (path.includes("/briefings") ? page([]) : page(runs)));
}

const awaiting = run({
  status: "awaiting_approval",
  pending_approval: {
    title: "t",
    content: "Twenty days [1].",
    citations: [{ number: 1, document_id: "d", document_name: "leave.txt", chunk_id: "c", page_number: 1, section_name: null, excerpt: "", score: 1 }],
    evidence_passages: 3,
  },
});

describe("WorkflowsPanel", () => {
  beforeEach(() => {
    apiMock.mockReset();
  });

  it("shows the draft for review and lets an admin approve with a note", async () => {
    route([awaiting]);
    render(<WorkflowsPanel workspaceId="w1" role="admin" />);
    expect(await screen.findByText("Twenty days [1].")).toBeInTheDocument();
    expect(screen.getByText(/leave\.txt/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Decision note"), "ok");
    await userEvent.click(screen.getByRole("button", { name: /approve/i }));
    expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/workflows/r1/decision", { method: "POST", body: { approve: true, note: "ok" } });
  });

  it("lets an admin reject", async () => {
    route([awaiting]);
    render(<WorkflowsPanel workspaceId="w1" role="owner" />);
    await userEvent.click(await screen.findByRole("button", { name: /reject/i }));
    expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/workflows/r1/decision", { method: "POST", body: { approve: false, note: null } });
  });

  it("does not offer approval to members", async () => {
    route([awaiting]);
    render(<WorkflowsPanel workspaceId="w1" role="member" />);
    expect(await screen.findByText("Twenty days [1].")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /approve/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Waiting for an owner or admin/)).toBeInTheDocument();
  });

  it("offers resume only for resumable failures", async () => {
    route([run({ id: "a", status: "failed", error_message: "provider down", result: { resumable: true } }), run({ id: "b", status: "failed", error_message: "unverifiable", result: { resumable: false } })]);
    render(<WorkflowsPanel workspaceId="w1" role="member" />);
    expect(await screen.findByText("provider down")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /resume/i })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: /resume/i }));
    expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/workflows/a/retry", { method: "POST" });
  });

  it("starts a run and clears the field", async () => {
    route([]);
    render(<WorkflowsPanel workspaceId="w1" role="member" />);
    const box = screen.getByLabelText("Research goal");
    await userEvent.type(box, "Brief me on leave");
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/workflows", { method: "POST", body: { goal: "Brief me on leave" } }));
    await waitFor(() => expect(box).toHaveValue(""));
  });

  it("viewers cannot start runs and never call the workflows endpoint", async () => {
    route([]);
    render(<WorkflowsPanel workspaceId="w1" role="viewer" />);
    expect(screen.queryByLabelText("Research goal")).not.toBeInTheDocument();
    await screen.findByText("None yet.");
    expect(apiMock.mock.calls.every(([p]) => !String(p).includes("/workflows"))).toBe(true);
  });

  it("surfaces API errors", async () => {
    apiMock.mockImplementation(async (path: string, opts?: { method?: string }) => {
      if (opts?.method === "POST") {
        const { ApiError } = await import("@/lib/api");
        throw new ApiError(409, "conflict", "This run is not waiting for approval");
      }
      return path.includes("/briefings") ? page([]) : page([awaiting]);
    });
    render(<WorkflowsPanel workspaceId="w1" role="admin" />);
    await userEvent.click(await screen.findByRole("button", { name: /approve/i }));
    expect(await screen.findByText("This run is not waiting for approval")).toBeInTheDocument();
  });
});

describe("WorkflowsPanel security notices", () => {
  it("warns approvers when the sources looked like prompt injection", async () => {
    apiMock.mockReset();
    const flagged = {
      ...awaiting,
      pending_approval: { ...awaiting.pending_approval!, warnings: ["suspicious_passages_flagged", "unsafe_output_removed"] },
    };
    apiMock.mockImplementation(async (path: string) => (path.includes("/briefings") ? page([]) : page([flagged])));
    render(<WorkflowsPanel workspaceId="w1" role="admin" />);
    expect(await screen.findByText(/instruction-like text/)).toBeInTheDocument();
    expect(screen.getByText(/removed/)).toBeInTheDocument();
  });
});
