import Link from "next/link";
import * as React from "react";

import { Brand } from "@/components/brand";
import { hasBackground, SiteBackground } from "@/components/site-image";
import { ThemeToggle } from "@/components/theme-toggle";


const BACKGROUNDS = {
  login: "authLogin",
  register: "authRegister",
} as const;

const AUTH_CONTENT = {
  login: {
    heading: "Your knowledge, finally within reach.",
    description:
      "Find answers across your organization's documents. Ask naturally, understand confidently, and verify every source.",
    highlights: [
      "Answers grounded in your documents",
      "Citations you can verify",
      "Your workspace, your permissions",
    ],
    quote: "Less searching. More understanding.",
  },
  register: {
    heading: "Build a smarter way to work.",
    description:
      "Bring your team's knowledge together. Create a workspace where information becomes accessible, searchable and useful.",
    highlights: [
      "Create your own knowledge workspace",
      "Invite and collaborate with your team",
      "Get answers backed by real sources",
    ],
    quote: "Turn scattered documents into shared knowledge.",
  },
} as const;

export function AuthFormShell({
  title,
  subtitle,
  children,
  footer,
  panel = "login",
}: {
  title: string;
  subtitle: string;
  children: React.ReactNode;
  footer: React.ReactNode;
  panel?: keyof typeof BACKGROUNDS;
}) {
  const slot = BACKGROUNDS[panel];
  const content = AUTH_CONTENT[panel];
  const hasImage = hasBackground(slot);

  return (
    <main className="min-h-screen bg-background lg:grid lg:grid-cols-2">
      {/* LEFT PANEL: Authentication */}
      <section className="relative flex min-h-screen flex-col px-6 py-8 sm:px-12 lg:px-14 xl:px-20">
        {/* Brand and theme toggle */}
        <div className="flex items-center justify-between">
          <Brand />
          <ThemeToggle />
        </div>

        {/* Authentication form */}
        <div className="flex flex-1 items-center justify-center py-12">
          <div className="w-full max-w-md">
            {/* Back navigation */}
            <Link
              href="/"
              className="mb-8 inline-flex items-center gap-2 text-sm text-muted-foreground transition-colors hover:text-foreground"
            >
              <span aria-hidden>←</span>
              Back to home
            </Link>

            {/* Heading */}
            <div className="mb-8 space-y-3">
              <h1 className="font-serif text-3xl font-medium tracking-tight sm:text-4xl">
                {title}
              </h1>

              <p className="text-sm leading-6 text-muted-foreground">
                {subtitle}
              </p>
            </div>

            {/* Existing login/register form */}
            {children}

            {/* Form footer */}
            <div className="mt-8 border-t border-border pt-6">
              <p className="text-sm leading-6 text-muted-foreground">
                {footer}
              </p>
            </div>
          </div>
        </div>

        {/* Bottom footer */}
        <div className="mt-auto flex flex-wrap items-center justify-between gap-3 border-t border-border pt-5 text-xs text-muted-foreground">
          <span>© {new Date().getFullYear()} AERA</span>
          <span>Knowledge you can trust.</span>
        </div>
      </section>

      {/* RIGHT PANEL: Image and brand messaging */}
      <section
        className={`relative isolate hidden min-h-screen flex-col overflow-hidden p-10 text-white lg:flex xl:p-14 ${
          hasImage
            ? "bg-brand"
            : "bg-[linear-gradient(145deg,#0d2b27_0%,#0b5f52_55%,#0b8b76_100%)]"
        }`}
      >
        {/* Background image */}
        <SiteBackground name={slot} />

        {/* Image overlay */}
        {hasImage && (
          <div
            aria-hidden
            className="absolute inset-0 bg-gradient-to-br from-black/70 via-black/40 to-black/70"
          />
        )}

        {/* Top branding */}
        <div className="relative z-10 flex items-center justify-between">
          <span className="text-sm font-semibold tracking-[0.2em]">AERA</span>
          {/* <Brand className="text-white" /> */}

          <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-xs font-medium tracking-wide backdrop-blur-md">
            KNOWLEDGE ASSISTANT
          </span>
        </div>

        {/* Main content */}
        <div className="relative z-10 my-auto max-w-xl py-16">
          <span className="mb-6 inline-flex rounded-full border border-white/20 bg-white/10 px-4 py-2 text-xs font-medium tracking-[0.15em] text-white/90 backdrop-blur-md">
            YOUR KNOWLEDGE. ONE PLACE.
          </span>

          <h2 className="font-serif text-4xl font-medium leading-[1.12] tracking-tight xl:text-6xl">
            {content.heading}
          </h2>

          <p className="mt-6 max-w-lg text-sm leading-7 text-white/80 sm:text-base">
            {content.description}
          </p>

          {/* Product highlights */}
          <ul className="mt-9 space-y-4">
            {content.highlights.map((item) => (
              <li
                key={item}
                className="flex items-center gap-3 text-sm text-white/90"
              >
                <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-white/15 text-[#3dd6b5]">
                  <svg
                    viewBox="0 0 20 20"
                    fill="none"
                    className="size-3.5"
                    aria-hidden
                  >
                    <path
                      d="m5 10 3.2 3.2L15 6.5"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>

                {item}
              </li>
            ))}
          </ul>
        </div>

        {/* Bottom message */}
        <div className="relative z-10 border-t border-white/20 pt-6">
          <p className="font-serif text-lg text-white/90">
            &ldquo;{content.quote}&rdquo;
          </p>

          <p className="mt-2 text-xs text-white/60">
            AERA · Your organization&apos;s knowledge assistant
          </p>
        </div>
      </section>
    </main>
  );
}
