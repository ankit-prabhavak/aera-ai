import Link from "next/link";
import { Suspense } from "react";

import { AuthFormShell } from "@/components/auth-form-shell";
import { RegisterForm } from "@/components/register-form";

export const metadata = { title: "Create account - AERA" };

export default function RegisterPage() {
  return (
    <AuthFormShell
      panel="register"
      title="Create your workspace"
      subtitle="Set up your organization and first knowledge workspace."
      footer={
        <>
          Already have an account?{" "}
          <Link href="/login" className="font-medium text-accent hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <Suspense fallback={null}>
        <RegisterForm />
      </Suspense>
    </AuthFormShell>
  );
}
