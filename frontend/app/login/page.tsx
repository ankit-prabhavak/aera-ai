import Link from "next/link";
import { Suspense } from "react";

import { AuthFormShell } from "@/components/auth-form-shell";
import { LoginForm } from "@/components/login-form";

export const metadata = { title: "Sign in - AERA" };

export default function LoginPage() {
  return (
    <AuthFormShell
      title="Sign in"
      subtitle="Welcome back to AERA."
      footer={
        <>
          New to AERA?{" "}
          <Link href="/register" className="font-medium text-accent hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      <Suspense fallback={null}>
        <LoginForm />
      </Suspense>
    </AuthFormShell>
  );
}
