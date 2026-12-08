import { Suspense } from "react";

import { AcceptInvitation } from "@/components/accept-invitation";
import { AuthFormShell } from "@/components/auth-form-shell";

export const metadata = { title: "Accept invitation - AERA", referrer: "no-referrer" };

export default function AcceptInvitationPage() {
  return (
    <AuthFormShell title="You're invited" subtitle="Join a team on AERA." footer={<span>Invitations expire and work once.</span>}>
      <Suspense fallback={null}>
        <AcceptInvitation />
      </Suspense>
    </AuthFormShell>
  );
}
