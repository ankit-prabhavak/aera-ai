import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AcceptInvitation } from "@/components/accept-invitation";
import { ApiError } from "@/lib/api";
import { safeNext } from "@/lib/utils";

const apiMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api: (...a: unknown[]) => apiMock(...a),
}));
const replace = vi.fn();
const params = { token: "tok-123456789012345678901" as string | null };
vi.mock("next/navigation", () => ({
  useSearchParams: () => ({ get: () => params.token }),
  useRouter: () => ({ replace }),
}));
const auth = { status: "unauthenticated", user: null as null | { email: string } };
vi.mock("@/components/auth-provider", () => ({ useAuth: () => auth }));

const preview = {
  organization_name: "Alpha Inc",
  workspace_name: "General",
  inviter_name: "Alice",
  email: "bob@x.com",
  role: "member",
};

describe("safeNext", () => {
  it("allows only same-site relative paths", () => {
    expect(safeNext("/invitations/accept?token=a")).toBe("/invitations/accept?token=a");
    for (const bad of [null, "", "https://evil.com", "//evil.com", "javascript:alert(1)", "/\\evil.com"]) {
      expect(safeNext(bad)).toBe("/dashboard");
    }
  });
});

describe("AcceptInvitation", () => {
  beforeEach(() => {
    apiMock.mockReset();
    replace.mockReset();
    params.token = "tok-123456789012345678901";
    auth.status = "unauthenticated";
    auth.user = null;
  });

  it("asks signed-out visitors to sign in or register, keeping the invite link", async () => {
    apiMock.mockResolvedValue(preview);
    render(<AcceptInvitation />);
    expect(await screen.findByText(/Alpha Inc/)).toBeInTheDocument();
    const signIn = screen.getByRole("link", { name: "Sign in" });
    expect(signIn).toHaveAttribute("href", expect.stringContaining("/login?next=%2Finvitations%2Faccept%3Ftoken%3D"));
    expect(screen.getByRole("link", { name: "Create account" })).toHaveAttribute("href", expect.stringContaining("/register?next="));
  });

  it("lets the invited user accept and opens the workspace", async () => {
    auth.status = "authenticated";
    auth.user = { email: "Bob@x.com" };
    apiMock.mockResolvedValueOnce(preview).mockResolvedValueOnce({ workspace_id: "w9" });
    render(<AcceptInvitation />);
    await userEvent.click(await screen.findByRole("button", { name: "Accept invitation" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/workspaces/w9"));
    expect(apiMock).toHaveBeenLastCalledWith("/invitations/accept", { method: "POST", body: { token: params.token } });
  });

  it("warns when signed in as a different address and offers no accept button", async () => {
    auth.status = "authenticated";
    auth.user = { email: "eve@x.com" };
    apiMock.mockResolvedValue(preview);
    render(<AcceptInvitation />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/invitation is for bob@x.com/);
    expect(screen.queryByRole("button", { name: "Accept invitation" })).not.toBeInTheDocument();
  });

  it("shows an invalid or expired invitation and handles a missing token", async () => {
    apiMock.mockRejectedValue(new ApiError(400, "bad_request", "Invalid or expired invitation"));
    const { unmount } = render(<AcceptInvitation />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid or expired invitation");
    unmount();
    params.token = null;
    render(<AcceptInvitation />);
    expect(screen.getByRole("alert")).toHaveTextContent(/incomplete/i);
  });
});
