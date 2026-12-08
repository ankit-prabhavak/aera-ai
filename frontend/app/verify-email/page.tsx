import { Suspense } from "react";

import { AuthFormShell } from "@/components/auth-form-shell";
import { VerifyEmail } from "@/components/verify-email";

export const metadata = { title: "Verify email - AERA", referrer: "no-referrer" };

export default function VerifyEmailPage() {
  return (
    <AuthFormShell title="Verify your email" subtitle="Confirming your address." footer={<span>Links work once.</span>}>
      <Suspense fallback={null}>
        <VerifyEmail />
      </Suspense>
    </AuthFormShell>
  );
}
