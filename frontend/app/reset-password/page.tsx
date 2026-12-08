import Link from "next/link";
import { Suspense } from "react";

import { AuthFormShell } from "@/components/auth-form-shell";
import { ResetPasswordForm } from "@/components/reset-password-form";

export const metadata = { title: "Choose a new password - AERA", referrer: "no-referrer" };

export default function ResetPasswordPage() {
  return (
    <AuthFormShell
      title="Choose a new password"
      subtitle="Use at least 10 characters with letters and digits."
      footer={
        <Link href="/login" className="font-medium text-accent hover:underline">
          Back to sign in
        </Link>
      }
    >
      <Suspense fallback={null}>
        <ResetPasswordForm />
      </Suspense>
    </AuthFormShell>
  );
}
