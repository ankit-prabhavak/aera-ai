"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { useForm } from "react-hook-form";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { ApiError } from "@/lib/api";
import { loginSchema, type LoginValues } from "@/lib/schemas";
import { safeNext } from "@/lib/utils";

export function LoginForm() {
  const { login, verifyMfa } = useAuth();
  const [challenge, setChallenge] = React.useState<string | null>(null);
  const [code, setCode] = React.useState("");
  const [verifying, setVerifying] = React.useState(false);
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [formError, setFormError] = React.useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginValues>({ resolver: zodResolver(loginSchema) });

  async function onSubmit(values: LoginValues) {
    setFormError(null);
    try {
      const result = await login(values);
      if (result) {
        setChallenge(result.mfaToken);
        return;
      }
      router.replace(next);
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
    }
  }

  async function onVerify(e: React.FormEvent) {
    e.preventDefault();
    if (!challenge) return;
    setFormError(null);
    setVerifying(true);
    try {
      await verifyMfa(challenge, code);
      router.replace(next);
    } catch (err) {
      const expired = err instanceof ApiError && /expired code request/i.test(err.message);
      if (expired) setChallenge(null);
      setFormError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setVerifying(false);
    }
  }

  if (challenge) {
    return (
      <form key="mfa" onSubmit={onVerify} className="space-y-4" noValidate>
        <p className="text-sm text-muted-foreground">
          Enter the 6-digit code from your authenticator app, or one of your recovery codes.
        </p>
        <Field
          label="Authentication code"
          autoComplete="one-time-code"
          inputMode="text"
          autoFocus
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        {formError ? (
          <p role="alert" className="text-sm text-danger">
            {formError}
          </p>
        ) : null}
        <Button type="submit" className="w-full" disabled={verifying || code.trim().length < 6}>
          {verifying ? "Verifying..." : "Verify and sign in"}
        </Button>
      </form>
    );
  }

  return (
    <form key="login" onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
      <Field label="Email" type="email" autoComplete="email" error={errors.email?.message} {...register("email")} />
      <Field
        label="Password"
        type="password"
        autoComplete="current-password"
        error={errors.password?.message}
        {...register("password")}
      />
      <div className="text-right text-sm">
        <Link href="/forgot-password" className="text-accent hover:underline">
          Forgot password?
        </Link>
      </div>
      {formError ? (
        <p role="alert" className="text-sm text-danger">
          {formError}
        </p>
      ) : null}
      <Button type="submit" className="w-full" disabled={isSubmitting}>
        {isSubmitting ? "Signing in..." : "Sign in"}
      </Button>
    </form>
  );
}