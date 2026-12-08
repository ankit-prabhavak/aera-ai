"use client";

import QRCode from "qrcode";
import * as React from "react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { api, ApiError } from "@/lib/api";

type Phase = "idle" | "setup" | "codes" | "disabling";

/** Enrol or remove TOTP two-factor authentication. The secret only ever exists in this tab's memory. */
export function MfaSettings() {
  const { user, refreshUser } = useAuth();
  const [phase, setPhase] = React.useState<Phase>("idle");
  const [secret, setSecret] = React.useState("");
  const [qr, setQr] = React.useState<string | null>(null);
  const [code, setCode] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [recovery, setRecovery] = React.useState<string[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  if (!user) return null;
  const enabled = user.mfa_enabled;

  const fail = (err: unknown, fallback: string) => setError(err instanceof ApiError ? err.message : fallback);

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const res = await api<{ secret: string; otpauth_uri: string }>("/auth/mfa/setup", { method: "POST" });
      setSecret(res.secret);
      setQr(await QRCode.toDataURL(res.otpauth_uri, { margin: 1, width: 192 }).catch(() => null));
      setCode("");
      setPhase("setup");
    } catch (err) {
      fail(err, "Could not start setup.");
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      const res = await api<{ recovery_codes: string[] }>("/auth/mfa/enable", { method: "POST", body: { code } });
      setRecovery(res.recovery_codes);
      setSecret("");
      setQr(null);
      setPhase("codes");
      await refreshUser();
    } catch (err) {
      fail(err, "Could not enable two-factor authentication.");
    } finally {
      setBusy(false);
    }
  }

  async function disable() {
    setBusy(true);
    setError(null);
    try {
      await api("/auth/mfa/disable", { method: "POST", body: { password, code } });
      setPassword("");
      setCode("");
      setPhase("idle");
      await refreshUser();
    } catch (err) {
      fail(err, "Could not disable two-factor authentication.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Two-factor authentication</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        {phase === "codes" ? (
          <div className="space-y-3">
            <p role="status">
              Two-factor authentication is on. Save these recovery codes now. Each works once, and they will not be
              shown again.
            </p>
            <ul className="grid grid-cols-2 gap-1 font-mono">
              {recovery.map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setRecovery([]);
                setPhase("idle");
              }}
            >
              I have saved them
            </Button>
          </div>
        ) : phase === "setup" ? (
          <div className="space-y-3">
            <p>Scan this with an authenticator app, or type the key in by hand, then enter the 6-digit code.</p>
            {qr ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={qr} alt="QR code for your authenticator app" width={192} height={192} />
            ) : null}
            <p>
              Key: <code className="select-all break-all font-mono">{secret}</code>
            </p>
            <Field label="Code from your app" autoComplete="one-time-code" inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} />
            <div className="flex gap-2">
              <Button size="sm" onClick={confirm} disabled={busy || code.trim().length < 6}>
                Turn on
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setPhase("idle")}>
                Cancel
              </Button>
            </div>
          </div>
        ) : phase === "disabling" ? (
          <div className="space-y-3">
            <Field label="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            <Field label="Authenticator or recovery code" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
            <div className="flex gap-2">
              <Button size="sm" variant="danger" onClick={disable} disabled={busy || !password || code.trim().length < 6}>
                Turn off
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setPhase("idle")}>
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <span>{enabled ? "On: sign-in asks for a code from your authenticator app." : "Off. Add a second step at sign-in."}</span>
            {enabled ? (
              <Button size="sm" variant="outline" onClick={() => setPhase("disabling")}>
                Turn off
              </Button>
            ) : (
              <Button size="sm" onClick={start} disabled={busy}>
                Set up
              </Button>
            )}
          </div>
        )}
        {error ? (
          <p role="alert" className="text-danger">
            {error}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
