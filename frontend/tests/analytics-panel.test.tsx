import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AnalyticsPanel } from "@/components/analytics-panel";
import type { Analytics } from "@/lib/types";

const apiMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api: (...a: unknown[]) => apiMock(...a),
}));

// Recharts needs real layout; jsdom has none, so render the container's children inertly.
vi.mock("recharts", () => {
  const Null = () => null;
  return {
    ResponsiveContainer: () => <div data-testid="chart" />,
    BarChart: Null, Bar: Null, CartesianGrid: Null, XAxis: Null, YAxis: Null, Tooltip: Null,
  };
});

const data: Analytics = {
  window_days: 30,
  since: "2026-11-01T00:00:00Z",
  daily: [
    { date: "2026-11-28", queries: 2 },
    { date: "2026-11-29", queries: 5 },
  ],
  quality: { answers: 7, grounded: 5, degraded: 1, no_evidence: 1, grounded_rate: 0.7143, degraded_rate: 0.1429, no_evidence_rate: 0.1429 },
  latency: { samples: 7, p50_ms: 820.4, p95_ms: 2400 },
  feedback: { up: 3, down: 1 },
  usage: [{ operation: "chat_answer", model: "m1", calls: 5, failures: 1, prompt_tokens: 12000, completion_tokens: 900, avg_latency_ms: 700 }],
  usage_totals: { calls: 5, failures: 1, prompt_tokens: 12000, completion_tokens: 900, estimated_cost: null },
  documents: { by_status: { indexed: 4, failed: 1 }, total: 5, total_size_bytes: 1000 },
  workflows: { awaiting_approval: 1 },
  categories: { factual: 7 },
};

describe("AnalyticsPanel", () => {
  beforeEach(() => apiMock.mockReset());

  it("shows quality, latency, feedback and usage; never invents a cost", async () => {
    apiMock.mockResolvedValue(data);
    render(<AnalyticsPanel workspaceId="w1" />);
    expect(await screen.findByText("71%")).toBeInTheDocument();
    expect(screen.getByText("820 ms")).toBeInTheDocument();
    expect(screen.getByText("3 / 1")).toBeInTheDocument();
    expect(screen.getByText("cost not configured")).toBeInTheDocument();
    expect(screen.getByText("chat_answer")).toBeInTheDocument();
    expect(screen.getByText(/4 indexed, 1 failed/)).toBeInTheDocument();
    expect(screen.getByText(/1 awaiting approval/)).toBeInTheDocument();
    expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/analytics?days=30");
  });

  it("reloads for another range and offers a table view of the chart", async () => {
    apiMock.mockResolvedValue(data);
    render(<AnalyticsPanel workspaceId="w1" />);
    await screen.findByTestId("chart");
    await userEvent.selectOptions(screen.getByLabelText("Time range"), "7");
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/analytics?days=7"));
    await userEvent.click(screen.getByRole("button", { name: "Show table" }));
    expect(screen.getByRole("cell", { name: "2026-11-29" })).toBeInTheDocument();
  });

  it("renders n/a for an empty window and surfaces errors", async () => {
    apiMock.mockResolvedValueOnce({ ...data, quality: { ...data.quality, answers: 0, grounded_rate: null, no_evidence_rate: null, degraded_rate: null }, latency: { samples: 0, p50_ms: null, p95_ms: null }, usage: [] });
    const { unmount } = render(<AnalyticsPanel workspaceId="w1" />);
    expect((await screen.findAllByText("n/a")).length).toBeGreaterThanOrEqual(3);
    expect(screen.getByText("No model calls in this period.")).toBeInTheDocument();
    unmount();
    apiMock.mockRejectedValueOnce(new Error("Forbidden"));
    render(<AnalyticsPanel workspaceId="w2" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Failed to load data");
  });
});
