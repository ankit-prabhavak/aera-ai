"use client";

import * as React from "react";

import { api, refreshSession, sessionRequest, setAccessToken } from "@/lib/api";
import type { LoginValues, RegisterValues } from "@/lib/schemas";
import type { Me, SessionResponse } from "@/lib/types";

type Status = "loading" | "authenticated" | "unauthenticated";

interface AuthContextValue {
  status: Status;
  user: Me | null;
  /** Resolves to null when signed in, or to a challenge when the account needs its second factor. */
  login: (values: LoginValues) => Promise<{ mfaToken: string } | null>;
  verifyMfa: (mfaToken: string, code: string) => Promise<void>;
  register: (values: RegisterValues) => Promise<void>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = React.useState<Status>("loading");
  const [user, setUser] = React.useState<Me | null>(null);

  // Restore the session on load from the httpOnly refresh cookie.
  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      const ok = await refreshSession();
      if (!ok) {
        if (!cancelled) setStatus("unauthenticated");
        return;
      }
      try {
        const me = await api<Me>("/users/me");
        if (!cancelled) {
          setUser(me);
          setStatus("authenticated");
        }
      } catch {
        if (!cancelled) setStatus("unauthenticated");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const establish = React.useCallback(async (session: SessionResponse) => {
    setAccessToken(session.access_token);
    setUser(await api<Me>("/users/me"));
    setStatus("authenticated");
  }, []);

  const value = React.useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      login: async (values) => {
        const res = await sessionRequest<SessionResponse | { mfa_required: true; mfa_token: string }>("login", values);
        if ("mfa_required" in res) return { mfaToken: res.mfa_token };
        await establish(res);
        return null;
      },
      verifyMfa: async (mfaToken, code) =>
        establish(await sessionRequest<SessionResponse>("mfa", { mfa_token: mfaToken, code })),
      register: async (values) => establish(await sessionRequest<SessionResponse>("register", values)),
      refreshUser: async () => setUser(await api<Me>("/users/me")),
      logout: async () => {
        await sessionRequest("logout").catch(() => null);
        setAccessToken(null);
        setUser(null);
        setStatus("unauthenticated");
      },
    }),
    [status, user, establish],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
