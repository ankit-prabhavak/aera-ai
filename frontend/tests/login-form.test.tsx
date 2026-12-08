import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LoginForm } from "@/components/login-form";
import { ApiError } from "@/lib/api";

const login = vi.fn();
const replace = vi.fn();

const verifyMfa = vi.fn();
vi.mock("@/components/auth-provider", () => ({ useAuth: () => ({ login, verifyMfa }) }));
const nextParam = { value: null as string | null };
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => ({ get: () => nextParam.value }),
}));

describe("LoginForm", () => {
  beforeEach(() => {
    login.mockReset();
    verifyMfa.mockReset();
    replace.mockReset();
    nextParam.value = null;
  });

  it("shows validation errors and does not call the API for empty input", async () => {
    render(<LoginForm />);
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByText("Email is required")).toBeInTheDocument();
    expect(screen.getByText("Password is required")).toBeInTheDocument();
    expect(login).not.toHaveBeenCalled();
  });

  it("rejects a malformed email before calling the API", async () => {
    render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "nope");
    await userEvent.type(screen.getByLabelText("Password"), "secret");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByText("Enter a valid email address")).toBeInTheDocument();
    expect(login).not.toHaveBeenCalled();
  });

  it("navigates to the dashboard on success", async () => {
    login.mockResolvedValueOnce(undefined);
    render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "ada@engines.com");
    await userEvent.type(screen.getByLabelText("Password"), "secret-123");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
    expect(login).toHaveBeenCalledWith({ email: "ada@engines.com", password: "secret-123" });
  });

  it("displays the server error message on failure and stays on the page", async () => {
    login.mockRejectedValueOnce(new ApiError(401, "unauthorized", "Invalid email or password"));
    render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "ada@engines.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-pass-1");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password");
    expect(replace).not.toHaveBeenCalled();
  });

  it("shows a generic message for unexpected errors", async () => {
    login.mockRejectedValueOnce(new Error("boom: internal detail"));
    render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "ada@engines.com");
    await userEvent.type(screen.getByLabelText("Password"), "secret-123");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong");
    expect(alert).not.toHaveTextContent("internal detail");
  });

  it("returns to a safe next path after signing in, and ignores external ones", async () => {
    login.mockResolvedValue(undefined);
    nextParam.value = "/invitations/accept?token=abc";
    const { unmount } = render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "a@b.com");
    await userEvent.type(screen.getByLabelText("Password"), "whatever-pass1");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/invitations/accept?token=abc"));
    unmount();
    replace.mockReset();
    nextParam.value = "https://evil.example/phish";
    render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "a@b.com");
    await userEvent.type(screen.getByLabelText("Password"), "whatever-pass1");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("asks for a second-factor code when the account has MFA, and signs in after it", async () => {
    login.mockResolvedValue({ mfaToken: "challenge-token" });
    verifyMfa.mockResolvedValue(undefined);
    render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "secret-pass1");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));

    const field = await screen.findByLabelText("Authentication code");
    expect(replace).not.toHaveBeenCalled();
    await userEvent.type(field, "123456");
    await userEvent.click(screen.getByRole("button", { name: /verify and sign in/i }));
    await waitFor(() => expect(verifyMfa).toHaveBeenCalledWith("challenge-token", "123456"));
    expect(replace).toHaveBeenCalledWith("/dashboard");
  });

  it("shows the server error and stays on the code step after a wrong code", async () => {
    login.mockResolvedValue({ mfaToken: "challenge-token" });
    verifyMfa.mockRejectedValue(new ApiError(401, "unauthorized", "Invalid code"));
    render(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "secret-pass1");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await userEvent.type(await screen.findByLabelText("Authentication code"), "000000");
    await userEvent.click(screen.getByRole("button", { name: /verify and sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid code");
    expect(screen.getByLabelText("Authentication code")).toBeInTheDocument();
  });
});
