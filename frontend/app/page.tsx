import { FileSearch, GitCompare, LockKeyhole, ShieldCheck, Workflow, Quote } from "lucide-react";
import Link from "next/link";

import { ThemeToggle } from "@/components/theme-toggle";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const capabilities = [
  { icon: Quote, title: "Source-grounded answers", body: "Answers cite the document, page and excerpt they came from, and say so when evidence is missing.", status: "planned" },
  { icon: FileSearch, title: "Hybrid retrieval", body: "Semantic and keyword search fused with reranking, always filtered by workspace permissions.", status: "planned" },
  { icon: GitCompare, title: "Document intelligence", body: "Summaries, cross-document comparison and structured extraction with references.", status: "planned" },
  { icon: Workflow, title: "Approved actions", body: "Agent workflows that pause for human approval before anything with consequences runs.", status: "planned" },
  { icon: ShieldCheck, title: "Tenant isolation and RBAC", body: "Organizations, workspaces and four roles enforced on the backend, not just in the UI.", status: "available" },
  { icon: LockKeyhole, title: "Auditable by design", body: "Sign-ins, membership changes and denied access attempts are recorded without storing secrets.", status: "available" },
] as const;

const industries = ["IT and engineering", "Banking and finance", "Healthcare administration", "Manufacturing", "Human resources"];

export default function Home() {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-6 py-4">
        <span className="text-lg font-semibold tracking-tight">AERA</span>
        <nav className="flex items-center gap-2">
          <ThemeToggle />
          <Link href="/login" className={buttonVariants({ variant: "ghost", size: "sm" })}>
            Sign in
          </Link>
          <Link href="/register" className={buttonVariants({ size: "sm" })}>
            Get started
          </Link>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-6xl flex-1 px-6">
        <section className="py-20 md:py-28">
          <p className="mb-4 text-sm font-medium text-accent">Assistant for Quick Response and Action</p>
          <h1 className="max-w-3xl text-4xl font-semibold tracking-tight md:text-6xl">
            Your organization&apos;s knowledge, searchable, verifiable and actionable.
          </h1>
          <p className="mt-6 max-w-2xl text-lg text-muted-foreground">
            AERA turns policies, manuals and reports into an assistant that finds the right evidence, shows its sources,
            and proposes actions that a person approves.
          </p>
          <div className="mt-8 flex gap-3">
            <Link href="/register" className={buttonVariants({ size: "lg" })}>
              Create your workspace
            </Link>
            <Link href="/login" className={cn(buttonVariants({ variant: "outline", size: "lg" }))}>
              Sign in
            </Link>
          </div>
        </section>

        <section aria-labelledby="capabilities" className="py-10">
          <h2 id="capabilities" className="text-2xl font-semibold tracking-tight">
            Capabilities
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">AERA is under active development. Status is shown honestly.</p>
          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {capabilities.map(({ icon: Icon, title, body, status }) => (
              <div key={title} className="rounded-lg border border-border p-5">
                <div className="flex items-center justify-between">
                  <Icon className="size-5 text-accent" aria-hidden />
                  <span
                    className={cn(
                      "rounded-full border px-2 py-0.5 text-xs",
                      status === "available" ? "border-success text-success" : "border-border text-muted-foreground",
                    )}
                  >
                    {status === "available" ? "Available" : "In development"}
                  </span>
                </div>
                <h3 className="mt-4 font-medium">{title}</h3>
                <p className="mt-1 text-sm text-muted-foreground">{body}</p>
              </div>
            ))}
          </div>
        </section>

        <section aria-labelledby="industries" className="py-10">
          <h2 id="industries" className="text-2xl font-semibold tracking-tight">
            Built for any knowledge-heavy team
          </h2>
          <ul className="mt-4 flex flex-wrap gap-2">
            {industries.map((name) => (
              <li key={name} className="rounded-full border border-border px-3 py-1 text-sm">
                {name}
              </li>
            ))}
          </ul>
        </section>
      </main>

      <footer className="mx-auto w-full max-w-6xl px-6 py-8 text-sm text-muted-foreground">
        AERA does not make autonomous decisions. Consequential actions always require human approval.
      </footer>
    </div>
  );
}
