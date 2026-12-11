import Link from "next/link";

import { Brand } from "@/components/brand";

const COLUMNS = [
  {
    title: "Product",
    links: [
      { href: "/#features", label: "Features" },
      { href: "/#how-it-works", label: "How it works" },
      { href: "/#use-cases", label: "Use cases" },
      { href: "/#security", label: "Security" },
    ],
  },
  {
    title: "Get started",
    links: [
      { href: "/register", label: "Create a workspace" },
      { href: "/login", label: "Sign in" },
      { href: "/forgot-password", label: "Reset your password" },
    ],
  },
  {
    title: "Help",
    links: [
      { href: "/#faq", label: "Questions and answers" },
      { href: "/#security", label: "How your data is handled" },
    ],
  },
];

export function SiteFooter() {
  return (
    <footer className="border-t border-border bg-card">
      <div className="mx-auto grid w-full max-w-6xl gap-10 px-6 py-14 md:grid-cols-[1.4fr_repeat(3,1fr)]">
        <div className="max-w-xs space-y-3">
          <Brand />
          <p className="text-sm text-muted-foreground">
            Answers your team can check. AERA reads your documents, cites its sources, and asks a person before it acts.
          </p>
        </div>
        {COLUMNS.map((col) => (
          <nav key={col.title} aria-label={col.title} className="space-y-3">
            <h2 className="text-sm font-semibold">{col.title}</h2>
            <ul className="space-y-2">
              {col.links.map((l) => (
                <li key={l.label}>
                  <Link href={l.href} className="text-sm text-muted-foreground hover:text-foreground">
                    {l.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        ))}
      </div>
      <div className="border-t border-border">
        <div className="mx-auto flex w-full max-w-6xl flex-col gap-2 px-6 py-5 text-xs text-muted-foreground sm:flex-row sm:items-center sm:justify-between">
          <p>&copy; {new Date().getFullYear()} AERA. All rights reserved.</p>
          <p>AI can make mistakes. Check the cited sources before you rely on an answer.</p>
        </div>
      </div>
    </footer>
  );
}
