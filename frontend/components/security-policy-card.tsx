"use client";

import * as React from "react";

import { useConfirm } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api, ApiError } from "@/lib/api";

interface Props {
  workspaceId: string;
  requireMfa: boolean;
  onChanged: () => void;
}

/** Owner-only: require two-factor authentication for everyone in the organization. */
export function SecurityPolicyCard({ workspaceId, requireMfa, onChanged }: Props) {
  const { confirm, dialog } = useConfirm();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);

  async function change(next: boolean) {
    if (
      next &&
      !(await confirm({
        title: "Require two-factor authentication?",
        message: "Members who have not enrolled will be blocked from this organization's workspaces until they do.",
        confirmLabel: "Require",
      }))
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api<{ require_mfa: boolean; members_without_mfa: number }>(
        `/workspaces/${workspaceId}/security`,
        { method: "PATCH", body: { require_mfa: next } },
      );
      if (res.require_mfa && res.members_without_mfa > 0) {
        setNotice(
          `${res.members_without_mfa} ${res.members_without_mfa === 1 ? "member has" : "members have"} not enrolled and will be blocked until they do.`,
        );
      }
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update the policy.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      {dialog}
      <CardHeader>
        <CardTitle>Security policy</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <span>
            {requireMfa
              ? "Two-factor authentication is required for every member of this organization."
              : "Two-factor authentication is optional."}
          </span>
          <Button size="sm" variant={requireMfa ? "outline" : "primary"} disabled={busy} onClick={() => change(!requireMfa)}>
            {requireMfa ? "Stop requiring" : "Require two-factor"}
          </Button>
        </div>
        {notice ? <p role="status">{notice}</p> : null}
        {error ? (
          <p role="alert" className="text-danger">
            {error}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
