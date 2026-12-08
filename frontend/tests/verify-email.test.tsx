import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const params = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => params }));
const auth = { user: null as null | { email: string; email_verified: boolean } };
vi.mock("@/components/auth-provider", () => ({ useAuth: () => ({ user: auth.user }) }));
const api = vi.fn();
vi.mock("@/lib/api", async () => {
  class ApiError extends Error {}
  return { api: (...a: unknown[]) => api(...a), ApiError };
});

import { VerifyEmail } from "@/components/verify-email";
import { VerifyEmailBanner } from "@/components/verify-email-banner";

beforeEach(() => {
  api.mockReset();
  params.delete("token");
  auth.user = null;
});

describe("VerifyEmail", () => {
  it("confirms the token once and shows success", async () => {
    params.set("token", "abc");
    api.mockResolvedValue(undefined);
    render(<VerifyEmail />);
    expect(await screen.findByText(/Your email is verified/)).toBeInTheDocument();
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith("/auth/email-verification/confirm", { method: "POST", body: { token: "abc" } });
  });

  it("explains a missing token without calling the API", () => {
    render(<VerifyEmail />);
    expect(screen.getByRole("alert")).toHaveTextContent(/incomplete/);
    expect(api).not.toHaveBeenCalled();
  });
});

describe("VerifyEmailBanner", () => {
  it("stays hidden when email is not configured", async () => {
    auth.user = { email: "a@b.com", email_verified: false };
    api.mockResolvedValue({ email: false });
    const { container } = render(<VerifyEmailBanner />);
    await waitFor(() => expect(api).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("stays hidden for verified users and does not even query features", () => {
    auth.user = { email: "a@b.com", email_verified: true };
    const { container } = render(<VerifyEmailBanner />);
    expect(container).toBeEmptyDOMElement();
    expect(api).not.toHaveBeenCalled();
  });

  it("offers resend for unverified users", async () => {
    auth.user = { email: "a@b.com", email_verified: false };
    api.mockResolvedValueOnce({ email: true }).mockResolvedValueOnce({ accepted: true });
    render(<VerifyEmailBanner />);
    await userEvent.click(await screen.findByRole("button", { name: /resend email/i }));
    expect(await screen.findByText(/Verification email sent/)).toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith("/auth/email-verification/resend", { method: "POST" });
  });
});
