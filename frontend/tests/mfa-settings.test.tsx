import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const refreshUser = vi.fn();
const auth = { user: { mfa_enabled: false } as { mfa_enabled: boolean } | null };
vi.mock("@/components/auth-provider", () => ({ useAuth: () => ({ user: auth.user, refreshUser }) }));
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
vi.mock("qrcode", () => ({ default: { toDataURL: vi.fn().mockResolvedValue("data:image/png;base64,AAAA") } }));

import { MfaSettings } from "@/components/mfa-settings";

beforeEach(() => {
  api.mockReset();
  refreshUser.mockReset();
  auth.user = { mfa_enabled: false };
});

describe("MfaSettings", () => {
  it("walks through setup, shows recovery codes once, then hides the secret", async () => {
    api
      .mockResolvedValueOnce({ secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/x" })
      .mockResolvedValueOnce({ recovery_codes: ["aaaaa-bbbbb", "ccccc-ddddd"] });
    render(<MfaSettings />);
    await userEvent.click(screen.getByRole("button", { name: "Set up" }));
    expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
    expect(screen.getByAltText(/QR code/)).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Code from your app"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText("aaaaa-bbbbb")).toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith("/auth/mfa/enable", { method: "POST", body: { code: "123456" } });
    expect(refreshUser).toHaveBeenCalled();
    expect(screen.queryByText("JBSWY3DPEHPK3PXP")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /saved them/i }));
    expect(screen.queryByText("aaaaa-bbbbb")).not.toBeInTheDocument();
  });

  it("shows a wrong-code error and keeps the setup open", async () => {
    api
      .mockResolvedValueOnce({ secret: "SECRETKEY", otpauth_uri: "otpauth://totp/x" })
      .mockRejectedValueOnce(new (await import("@/lib/api")).ApiError(400, "bad_request", "That code is not correct"));
    render(<MfaSettings />);
    await userEvent.click(screen.getByRole("button", { name: "Set up" }));
    await userEvent.type(await screen.findByLabelText("Code from your app"), "000000");
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That code is not correct");
    expect(screen.getByText("SECRETKEY")).toBeInTheDocument();
  });

  it("requires password and code to turn it off", async () => {
    auth.user = { mfa_enabled: true };
    api.mockResolvedValue(undefined);
    render(<MfaSettings />);
    await userEvent.click(screen.getByRole("button", { name: "Turn off" }));
    const off = screen.getByRole("button", { name: "Turn off" });
    expect(off).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Password"), "pw-123456789");
    await userEvent.type(screen.getByLabelText("Authenticator or recovery code"), "654321");
    await userEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith("/auth/mfa/disable", {
        method: "POST",
        body: { password: "pw-123456789", code: "654321" },
      }),
    );
  });
});
