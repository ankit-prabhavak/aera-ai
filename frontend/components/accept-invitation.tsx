"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, buttonVariants } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import type { InvitationPreview } from "@/lib/types";

export function AcceptInvitation() {
  const token = useSearchParams().get("token");
  const { status, user } = useAuth();
  const router = useRouter();
  const [preview, setPreview] = React.useState<InvitationPreview | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    if (!token) return;
    let cancelled = false;
    api<InvitationPreview>("/invitations/preview", { method: "POST", body: { token } })
      .then((p) => !cancelled && setPreview(p))
      .catch((err) => !cancelled && setError(err instanceof ApiError ? err.message : "Could not load the invitation."));
    return () => {
      cancelled = true;
    };
  }, [token]);

  if (!token) {
    return (
      <p role="alert" className="text-sm text-danger">
        This invitation link is incomplete. Ask the sender to invite you again.
      </p>
    );
  }
  if (error) {
    return (
      <p role="alert" className="text-sm text-danger">
        {error}
      </p>
    );
  }
  if (!preview || status === "loading") return <p className="text-sm text-muted-foreground">Loading invitation...</p>;

  const here = `/invitations/accept?token=${encodeURIComponent(token)}`;
  const next = encodeURIComponent(here);

  async function accept() {
    setBusy(true);
    setError(null);
    try {
      const res = await api<{ workspace_id: string }>("/invitations/accept", { method: "POST", body: { token } });
      router.replace(`/workspaces/${res.workspace_id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not accept the invitation.");
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <p className="text-sm">
        <strong>{preview.inviter_name}</strong> invited <strong>{preview.email}</strong> to join{" "}
        <strong>{preview.organization_name}</strong> (workspace {preview.workspace_name}) as <strong>{preview.role}</strong>.
      </p>
      {status === "authenticated" && user ? (
        user.email.toLowerCase() === preview.email.toLowerCase() ? (
          <Button className="w-full" onClick={accept} disabled={busy}>
            {busy ? "Joining..." : "Accept invitation"}
          </Button>
        ) : (
          <p role="alert" className="text-sm text-danger">
            You are signed in as {user.email}, but this invitation is for {preview.email}. Sign out and use the invited address.
          </p>
        )
      ) : (
        <div className="space-y-2 text-sm">
          <p>Sign in or create an account with {preview.email} to accept.</p>
          <div className="flex gap-2">
            <Link href={`/login?next=${next}`} className={`${buttonVariants()} flex-1`}>
              Sign in
            </Link>
            <Link href={`/register?next=${next}`} className={`${buttonVariants({ variant: "outline" })} flex-1`}>
              Create account
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
