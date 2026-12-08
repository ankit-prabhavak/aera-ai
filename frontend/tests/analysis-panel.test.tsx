import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AnalysisPanel } from "@/components/analysis-panel";

const apiMock = vi.fn();
const downloadMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api: (...a: unknown[]) => apiMock(...a),
  apiDownload: (...a: unknown[]) => downloadMock(...a),
}));

const doc = (id: string, filename: string, status = "indexed") => ({ id, filename, status });
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 20, offset: 0 });
const cite = { number: 1, document_id: "d1", document_name: "a.txt", chunk_id: "c1", page_number: 1, section_name: null, excerpt: "Rent is 5,000", score: 1 };

function routes(extra: Record<string, unknown> = {}, history: unknown[] = []) {
  apiMock.mockImplementation(async (path: string, opts?: { method?: string }) => {
    if (path.includes("/documents")) return page([doc("d1", "a.txt"), doc("d2", "b.txt"), doc("d3", "c.txt", "processing")]);
    if (path.includes("/analyses?") ) return page(history);
    for (const [k, v] of Object.entries(extra)) if (path.endsWith(k) && opts?.method === "POST") return v;
    throw new Error(`unexpected ${path}`);
  });
}

describe("AnalysisPanel", () => {
  beforeEach(() => {
    apiMock.mockReset();
    downloadMock.mockReset();
  });

  it("only offers indexed documents and summarizes with the chosen focus", async () => {
    routes({ "/analyses/summarize": { id: "r1", kind: "summary", title: "Summary: a.txt", output: { summary: "Rent is fixed [1]." }, citations: [cite], meta: { warnings: ["no_citations"] }, created_at: "" } });
    render(<AnalysisPanel workspaceId="w1" />);
    const select = await screen.findByRole("combobox", { name: "Document" });
    expect(within(select).queryByText("c.txt")).not.toBeInTheDocument();
    await userEvent.selectOptions(select, "d1");
    await userEvent.type(screen.getByLabelText(/Focus/), "rent");
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("Rent is fixed [1].")).toBeInTheDocument();
    expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/analyses/summarize", { method: "POST", body: { document_id: "d1", focus: "rent" } });
    expect(screen.getByText(/could not be verified/)).toBeInTheDocument();
    expect(screen.getByText(/\[1\] a\.txt, page 1/)).toBeInTheDocument();
  });

  it("requires two different documents to compare and renders the difference table", async () => {
    routes({
      "/analyses/compare": {
        id: "r2", kind: "comparison", title: "Comparison", citations: [cite], meta: {}, created_at: "",
        output: { summary: "Rents differ.", summary_sources: [1], similarities: [], differences: [{ aspect: "Rent", positions: [{ document: "a.txt", position: "5,000", sources: [1] }, { document: "b.txt", position: "6,500", sources: [2] }] }] },
      },
    });
    render(<AnalysisPanel workspaceId="w1" />);
    await userEvent.click(await screen.findByRole("tab", { name: "Compare" }));
    const run = screen.getByRole("button", { name: "Run" });
    expect(run).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "First document" }), "d1");
    expect(within(screen.getByRole("combobox", { name: "Second document" })).queryByText("a.txt")).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Second document" }), "d2");
    await userEvent.click(run);
    expect(await screen.findByText("Rent")).toBeInTheDocument();
    expect(screen.getByText("6,500")).toBeInTheDocument();
    expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/analyses/compare", { method: "POST", body: { document_ids: ["d1", "d2"], focus: null } });
  });

  it("extracts fields and labels withheld values", async () => {
    routes({
      "/analyses/extract": {
        id: "r3", kind: "extraction", title: "Extraction", citations: [cite], meta: { warnings: ["unverified_values_withheld"] }, created_at: "",
        output: { fields: [
          { name: "monthly_rent", value: 5000, status: "found", quote: "Rent is 5,000", source: 1 },
          { name: "deposit", value: null, status: "unverified", quote: null, source: null },
        ] },
      },
    });
    render(<AnalysisPanel workspaceId="w1" />);
    await userEvent.click(await screen.findByRole("tab", { name: "Extract" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Document" }), "d1");
    await userEvent.type(screen.getByLabelText("Field 1 name"), "monthly_rent");
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("Withheld: quote not verified")).toBeInTheDocument();
    expect(screen.getByText("5000")).toBeInTheDocument();
    const call = apiMock.mock.calls.find(([p]) => p.endsWith("/analyses/extract"))!;
    expect(call[1].body.fields).toEqual([{ name: "monthly_rent", type: "string", description: "" }]);
  });

  it("shows the server's error, e.g. when no AI model is configured", async () => {
    const { ApiError } = await import("@/lib/api");
    apiMock.mockImplementation(async (path: string, opts?: { method?: string }) => {
      if (path.includes("/documents")) return page([doc("d1", "a.txt")]);
      if (path.includes("/analyses?")) return page([]);
      if (opts?.method === "POST") throw new ApiError(503, "service_unavailable", "No AI model is configured, so this analysis is unavailable.");
      throw new Error("unexpected");
    });
    render(<AnalysisPanel workspaceId="w1" />);
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Document" }), "d1");
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No AI model is configured");
  });

  it("builds a report from selected history items and downloads exports", async () => {
    const hist = [{ id: "h1", kind: "summary", title: "Summary: a.txt", created_at: "" }, { id: "h2", kind: "report", title: "Old report", created_at: "" }];
    routes({ "/reports": { id: "rep1", kind: "report", title: "Q4", output: { sections: [{}] }, citations: [], meta: {}, created_at: "" } }, hist);
    downloadMock.mockResolvedValue({ blob: new Blob(["x"]), filename: "q4.docx" });
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    render(<AnalysisPanel workspaceId="w1" />);
    expect(screen.queryByLabelText(/Include Old report/)).not.toBeInTheDocument(); // reports can't nest
    await userEvent.click(await screen.findByLabelText("Include Summary: a.txt in report"));
    await userEvent.type(screen.getByLabelText("Report title"), "Q4");
    await userEvent.click(screen.getByRole("button", { name: /Create report \(1\)/ }));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/workspaces/w1/reports", { method: "POST", body: { title: "Q4", analysis_ids: ["h1"] } }));
    await userEvent.click(await screen.findByRole("button", { name: "Word" }));
    expect(downloadMock).toHaveBeenCalledWith("/workspaces/w1/analyses/rep1/export?format=docx");
  });
});
