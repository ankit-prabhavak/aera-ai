"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import * as React from "react";

import { api, ApiError } from "@/lib/api";

export function VerifyEmail() {
  const token = useSearchParams().get("token");
  const [state, setState] = React.useState<"working" | "done" | "error">(token ? "working" : "error");
  const [message, setMessage] = React.useState(token ? "" : "This verification link is incomplete.");
  const started = React.useRef(false);

  React.useEffect(() => {
    // Strict-mode safe: the token is single-use, so only ever send it once.
    if (!token || started.current) return;
    started.current = true;
    api("/auth/email-verification/confirm", { method: "POST", body: { token } })
      .then(() => setState("done"))
      .catch((err) => {
        setMessage(err instanceof ApiError ? err.message : "Could not verify your email.");
        setState("error");
      });
  }, [token]);

  if (state === "working") return <p className="text-sm text-muted-foreground" role="status">Verifying...</p>;
  if (state === "done") {
    return (
      <p role="status" className="text-sm">
        Your email is verified.{" "}
        <Link href="/dashboard" className="font-medium text-accent hover:underline">
          Continue to AERA
        </Link>
      </p>
    );
  }
  return (
    <p role="alert" className="text-sm text-danger">
      {message} Sign in and use &ldquo;Resend email&rdquo; to get a new link.
    </p>
  );
}
