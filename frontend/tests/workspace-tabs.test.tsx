import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import WorkspacePage from "@/app/(app)/workspaces/[id]/page";

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api: async () => ({ id: "ws1", name: "General", description: null, my_role: "viewer", organization_id: "o1" }),
}));
vi.mock("@/components/analytics-panel", () => ({ AnalyticsPanel: () => null }));
vi.mock("@/components/analysis-panel", () => ({ AnalysisPanel: () => null }));
vi.mock("@/components/chat-panel", () => ({ ChatPanel: () => <p>chat here</p> }));
vi.mock("@/components/workflows-panel", () => ({ WorkflowsPanel: () => null }));
vi.mock("@/components/documents-panel", () => ({ DocumentsPanel: () => null }));
vi.mock("@/components/members-panel", () => ({ MembersPanel: () => null }));
vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "ws1" }),
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/workspaces/ws1",
  useSearchParams: () => ({ get: () => null }),
}));

describe("workspace tabs", () => {
  it("opens on Chat and hides tabs a viewer may not use", async () => {
    render(<WorkspacePage />);
    expect(await screen.findByText("chat here")).toBeVisible();
    expect(screen.getByRole("tab", { name: "Chat", selected: true })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Analyze" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Analytics" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Team" })).toBeInTheDocument();
  });
});
