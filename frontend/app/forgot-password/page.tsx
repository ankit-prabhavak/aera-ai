import Link from "next/link";

import { AuthFormShell } from "@/components/auth-form-shell";
import { ForgotPasswordForm } from "@/components/forgot-password-form";

export const metadata = { title: "Reset password - AERA" };

export default function ForgotPasswordPage() {
  return (
    <AuthFormShell
      title="Reset your password"
      subtitle="Enter your email and we will send a reset link."
      footer={
        <Link href="/login" className="font-medium text-accent hover:underline">
          Back to sign in
        </Link>
      }
    >
      <ForgotPasswordForm />
    </AuthFormShell>
  );
}
