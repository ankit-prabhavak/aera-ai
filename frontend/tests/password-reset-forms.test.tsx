import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ForgotPasswordForm } from "@/components/forgot-password-form";
import { ResetPasswordForm } from "@/components/reset-password-form";
import { ApiError } from "@/lib/api";

const apiMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api: (...a: unknown[]) => apiMock(...a),
}));
let token: string | null = "tok-123456789012345678901";
vi.mock("next/navigation", () => ({ useSearchParams: () => ({ get: () => token }) }));

describe("ForgotPasswordForm", () => {
  beforeEach(() => apiMock.mockReset());

  it("validates the email before calling the API", async () => {
    render(<ForgotPasswordForm />);
    await userEvent.type(screen.getByLabelText("Email"), "nope");
    await userEvent.click(screen.getByRole("button", { name: /send reset link/i }));
    expect(await screen.findByText("Enter a valid email address")).toBeInTheDocument();
    expect(apiMock).not.toHaveBeenCalled();
  });

  it("shows the same neutral confirmation after submitting", async () => {
    apiMock.mockResolvedValue({ status: "accepted" });
    render(<ForgotPasswordForm />);
    await userEvent.type(screen.getByLabelText("Email"), "a@b.com");
    await userEvent.click(screen.getByRole("button", { name: /send reset link/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/if an account exists/i);
    expect(apiMock).toHaveBeenCalledWith("/auth/password-reset/request", { method: "POST", body: { email: "a@b.com" } });
  });
});

describe("ResetPasswordForm", () => {
  beforeEach(() => {
    apiMock.mockReset();
    token = "tok-123456789012345678901";
  });

  it("requires matching strong passwords", async () => {
    render(<ResetPasswordForm />);
    await userEvent.type(screen.getByLabelText("New password"), "longenoughpass1");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "different-pass2");
    await userEvent.click(screen.getByRole("button", { name: /set new password/i }));
    expect(await screen.findByText("Passwords do not match")).toBeInTheDocument();
    expect(apiMock).not.toHaveBeenCalled();
  });

  it("submits the token with the new password and confirms", async () => {
    apiMock.mockResolvedValue(undefined);
    render(<ResetPasswordForm />);
    await userEvent.type(screen.getByLabelText("New password"), "longenoughpass1");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "longenoughpass1");
    await userEvent.click(screen.getByRole("button", { name: /set new password/i }));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/auth/password-reset/confirm", {
        method: "POST",
        body: { token: "tok-123456789012345678901", new_password: "longenoughpass1" },
      }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(/password has been changed/i);
  });

  it("shows the server's message for an invalid or expired link", async () => {
    apiMock.mockRejectedValue(new ApiError(400, "bad_request", "Invalid or expired reset link"));
    render(<ResetPasswordForm />);
    await userEvent.type(screen.getByLabelText("New password"), "longenoughpass1");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "longenoughpass1");
    await userEvent.click(screen.getByRole("button", { name: /set new password/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid or expired reset link");
  });

  it("explains a link without a token", () => {
    token = null;
    render(<ResetPasswordForm />);
    expect(screen.getByRole("alert")).toHaveTextContent(/incomplete/i);
  });
});
