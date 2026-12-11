import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import WorkspacePage from "@/app/(app)/workspaces/[id]/page";

const apiMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api: (...a: unknown[]) => apiMock(...a),
}));
vi.mock("@/components/analytics-panel", () => ({ AnalyticsPanel: () => null }));
vi.mock("@/components/analysis-panel", () => ({ AnalysisPanel: () => null }));
vi.mock("@/components/chat-panel", () => ({ ChatPanel: () => null }));
vi.mock("@/components/workflows-panel", () => ({ WorkflowsPanel: () => null }));
vi.mock("@/components/documents-panel", () => ({ DocumentsPanel: () => null }));
vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "ws1" }),
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/workspaces/ws1",
  useSearchParams: () => ({ get: () => "team" }),
}));
vi.mock("@/components/auth-provider", () => ({ useAuth: () => ({ user: { id: "me", email: "me@x.com" } }) }));

function setup(myRole: "owner" | "admin") {
  apiMock.mockImplementation(async (path: string, opts?: { method?: string }) => {
    if (path === "/workspaces/ws1") return { id: "ws1", name: "General", description: null, my_role: myRole, organization_id: "o1" };
    if (path.startsWith("/workspaces/ws1/members?"))
      return {
        items: [
          { user_id: "me", email: "me@x.com", full_name: "Me", role: "owner", mfa_enabled: true },
          { user_id: "u2", email: "bob@x.com", full_name: "Bob", role: "member", mfa_enabled: true },
          { user_id: "u3", email: "cy@x.com", full_name: "Cy", role: "member", mfa_enabled: false },
        ],
        total: 3,
        limit: 100,
        offset: 0,
      };
    if (path.startsWith("/workspaces/ws1/invitations")) return { items: [], total: 0, limit: 100, offset: 0 };
    if (opts?.method === "POST") return undefined;
    return {};
  });
}

describe("member MFA reset", () => {
  beforeEach(() => {
    apiMock.mockReset();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lets an owner reset only another member who has MFA, after confirming", async () => {
    setup("owner");
    render(<WorkspacePage />);
    const button = await screen.findByRole("button", { name: /Reset two-factor authentication for bob@x.com/ });
    expect(screen.queryByRole("button", { name: /Reset two-factor authentication for cy@x.com/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Reset two-factor authentication for me@x.com/ })).toBeNull();

    await userEvent.click(button);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("bob@x.com");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reset" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/workspaces/ws1/members/u2/mfa-reset", { method: "POST" }),
    );
  });

  it("does nothing when the owner cancels the confirmation", async () => {
    setup("owner");
    render(<WorkspacePage />);
    await userEvent.click(await screen.findByRole("button", { name: /Reset two-factor authentication for bob@x.com/ }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(apiMock).not.toHaveBeenCalledWith("/workspaces/ws1/members/u2/mfa-reset", expect.anything());
  });

  it("does not offer the reset to admins", async () => {
    setup("admin");
    render(<WorkspacePage />);
    await screen.findByText("Bob");
    expect(screen.queryByRole("button", { name: /Reset two-factor/ })).toBeNull();
  });

  it("shows the owner-only security policy card to owners but not admins", async () => {
    setup("owner");
    const { unmount } = render(<WorkspacePage />);
    expect(await screen.findByText("Security policy")).toBeInTheDocument();
    unmount();
    setup("admin");
    render(<WorkspacePage />);
    await screen.findByText("Bob");
    expect(screen.queryByText("Security policy")).toBeNull();
  });

  it("explains an MFA block and links to enrolment instead of a bare error", async () => {
    const { ApiError } = await import("@/lib/api");
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/workspaces/ws1")
        throw new ApiError(403, "mfa_required", "This organization requires two-factor authentication.");
      return { items: [], total: 0, limit: 100, offset: 0 };
    });
    render(<WorkspacePage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("requires two-factor authentication");
    expect(screen.getByRole("link", { name: "Set up two-factor authentication" })).toHaveAttribute("href", "/dashboard");
  });
});
