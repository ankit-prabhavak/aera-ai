"use client";

import * as React from "react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";

/** Shown only when the account is unverified AND this deployment can actually send email. */
export function VerifyEmailBanner() {
  const { user } = useAuth();
  const [emailEnabled, setEmailEnabled] = React.useState(false);
  const [state, setState] = React.useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = React.useState<string | null>(null);
  const needsCheck = user !== null && !user.email_verified;

  React.useEffect(() => {
    if (!needsCheck) return;
    let cancelled = false;
    api<{ email: boolean }>("/auth/features")
      .then((f) => !cancelled && setEmailEnabled(f.email))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [needsCheck]);

  if (!needsCheck || !emailEnabled) return null;

  async function resend() {
    setState("sending");
    setError(null);
    try {
      await api("/auth/email-verification/resend", { method: "POST" });
      setState("sent");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send the email.");
      setState("idle");
    }
  }

  return (
    <div role="status" className="border-b border-border bg-muted/50">
      <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center gap-3 px-6 py-2 text-sm">
        <span>
          {state === "sent"
            ? "Verification email sent. Check your inbox."
            : `Please confirm ${user?.email} to finish setting up your account.`}
        </span>
        {state !== "sent" ? (
          <Button size="sm" variant="outline" onClick={resend} disabled={state === "sending"}>
            {state === "sending" ? "Sending..." : "Resend email"}
          </Button>
        ) : null}
        {error ? <span className="text-danger">{error}</span> : null}
      </div>
    </div>
  );
}
