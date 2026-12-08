import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.fn();
vi.mock("@/lib/api", async () => {
  class ApiError extends Error {
    constructor(
      public status: number,
      public code: string,
      message: string,
    ) {
      super(message);
    }
  }
  return { api: (...a: unknown[]) => api(...a), ApiError };
});

import { SecurityPolicyCard } from "@/components/security-policy-card";

describe("SecurityPolicyCard", () => {
  beforeEach(() => {
    api.mockReset();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("asks for confirmation, enables the policy and reports who will be blocked", async () => {
    const onChanged = vi.fn();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    api.mockResolvedValue({ require_mfa: true, members_without_mfa: 2 });
    render(<SecurityPolicyCard workspaceId="ws1" requireMfa={false} onChanged={onChanged} />);
    await userEvent.click(screen.getByRole("button", { name: "Require two-factor" }));
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith("/workspaces/ws1/security", { method: "PATCH", body: { require_mfa: true } }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("2 members have not enrolled");
    expect(onChanged).toHaveBeenCalled();
  });

  it("does nothing when the confirmation is cancelled", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<SecurityPolicyCard workspaceId="ws1" requireMfa={false} onChanged={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Require two-factor" }));
    expect(api).not.toHaveBeenCalled();
  });

  it("turns the policy off without a prompt", async () => {
    const confirm = vi.spyOn(window, "confirm");
    api.mockResolvedValue({ require_mfa: false, members_without_mfa: 0 });
    render(<SecurityPolicyCard workspaceId="ws1" requireMfa onChanged={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Stop requiring" }));
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith("/workspaces/ws1/security", { method: "PATCH", body: { require_mfa: false } }),
    );
    expect(confirm).not.toHaveBeenCalled();
  });

  it("shows the server's reason when the owner has not enrolled yet", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { ApiError } = await import("@/lib/api");
    api.mockRejectedValue(new ApiError(409, "conflict", "Turn on your own two-factor authentication first"));
    render(<SecurityPolicyCard workspaceId="ws1" requireMfa={false} onChanged={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Require two-factor" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Turn on your own two-factor");
  });
});
