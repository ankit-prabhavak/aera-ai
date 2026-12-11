import {
  BarChart3,
  Building2,
  FileSearch,
  FileText,
  GitCompare,
  KeyRound,
  ScrollText,
  SearchX,
  SendHorizontal,
  ShieldAlert,
  EyeOff,
  UserCog,
  Users,
  Workflow,
} from "lucide-react";
import Link from "next/link";
import type * as React from "react";

import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import {
  hasBackground,
  SiteBackground,
  SiteImage,
} from "@/components/site-image";
import { buttonVariants } from "@/components/ui/button";

const CARD_BACKGROUNDS = {
  answer: "cardAnswers",
  diff: "cardAnalysis",
  approve: "cardBriefs",
  spaces: "cardWorkspaces",
  bars: "cardInsights",
  export: "cardExport",
} as const;

const FEATURES = [
  {
    icon: FileSearch,
    visual: "answer",
    title: "Answers with sources",
    body: "Ask in plain language. Every statement points to the document and page it came from, and you can open the exact passage.",
  },
  {
    icon: GitCompare,
    visual: "diff",
    title: "Summaries, comparisons and extraction",
    body: "Summarize a long report, compare two versions of a policy, or pull the fields you need. Unsupported statements are removed before you see them.",
  },
  {
    icon: Workflow,
    visual: "approve",
    title: "Research briefs you approve",
    body: "An agent searches your documents and drafts a briefing. Nothing is saved until an owner or admin approves it.",
  },
  {
    icon: Users,
    visual: "spaces",
    title: "Workspaces for each team",
    body: "Give HR, IT and finance their own space. Four roles decide who can ask, upload and manage.",
  },
  {
    icon: BarChart3,
    visual: "bars",
    title: "See what your team asks",
    body: "Admins get usage, response times and how often answers were backed by sources, so you know if the knowledge base is working.",
  },
  {
    icon: FileText,
    visual: "export",
    title: "Take it with you",
    body: "Export any summary or comparison as a Word file or Markdown, with its sources attached.",
  },
] as const;

const STEPS = [
  {
    title: "Upload your documents",
    body: "Add PDF, Word, text, Markdown or CSV files. AERA reads them and gets them ready to search.",
  },
  {
    title: "Ask a question",
    body: "Type it the way you would ask a colleague. AERA finds the relevant passages and writes the answer.",
  },
  {
    title: "Check the sources",
    body: "Open any citation to read the passage behind it. If the documents don't answer the question, AERA says so.",
  },
] as const;

const SECURITY = [
  {
    icon: Building2,
    text: "Each organization's data stays separate. Every request is checked against your workspace and role on the server.",
  },
  {
    icon: UserCog,
    text: "Four roles: owner, admin, member and viewer. Viewers can read but cannot ask or change anything.",
  },
  {
    icon: KeyRound,
    text: "Two-factor sign-in with an authenticator app. Owners can require it for everyone in the organization.",
  },
  {
    icon: ShieldAlert,
    text: "Passages that look like instructions are treated as data and never followed.",
  },
  {
    icon: ScrollText,
    text: "Sign-ins, membership changes and denied access attempts are recorded in an audit log.",
  },
  {
    icon: EyeOff,
    text: "Troubleshooting traces never contain your questions, answers or document text.",
  },
] as const;

const USE_CASES = [
  {
    team: "People and HR",
    question:
      "How many days of leave carry over, and who approves an exception?",
  },
  {
    team: "IT and engineering",
    question: "What are the steps to roll back a failed deployment?",
  },
  {
    team: "Finance",
    question: "Which expenses need a second approval above the travel limit?",
  },
  {
    team: "Operations",
    question: "What is the escalation path when a supplier misses a delivery?",
  },
] as const;

const FAQ = [
  {
    q: "Which files can I upload?",
    a: "PDF, Word (.docx), plain text, Markdown and CSV. Scanned PDFs without selectable text are not supported yet, and AERA tells you when a file can't be read.",
  },
  {
    q: "Do my documents leave AERA?",
    a: "Files are stored in your workspace and searched with a model that runs on the server. To write an answer, the passages relevant to your question are sent to the AI provider your administrator has configured. Without one, AERA shows the matching passages instead.",
  },
  {
    q: "What if the documents don't contain the answer?",
    a: "AERA says it couldn't find anything instead of guessing. It does not use outside knowledge to fill gaps.",
  },
  {
    q: "Can the AI be wrong?",
    a: "Yes. That is why every answer carries citations and why statements that the documents don't support are removed. Open the source before you rely on an important answer.",
  },
  {
    q: "Who can see my documents?",
    a: "Only members of the workspace they were uploaded to, according to their role. Other workspaces and other organizations can't see them.",
  },
  {
    q: "Can I get an answer out as a file?",
    a: "Yes. Summaries, comparisons and extractions export as Word or Markdown, with their sources.",
  },
] as const;

export default function Home() {
  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />

      <main className="flex-1">
        {/* Hero */}
        <section className="mx-auto grid w-full max-w-6xl items-center gap-12 px-6 pb-20 pt-16 md:pt-24 lg:grid-cols-[1.05fr_1fr]">
          <div>
            <h1 className="font-serif text-4xl font-medium leading-[1.08] tracking-tight md:text-6xl">
              Ask your documents. See where every answer comes from.
            </h1>
            <p className="mt-6 max-w-xl text-lg text-muted-foreground">
              Upload your policies, runbooks and reports. AERA answers in plain
              language, cites the page and passage, and says so when the
              documents don&apos;t have the answer.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/register" className={buttonVariants({ size: "lg" })}>
                Create your workspace
              </Link>
              <Link
                href="/login"
                className={buttonVariants({ variant: "outline", size: "lg" })}
              >
                Sign in
              </Link>
            </div>
            <p className="mt-4 text-sm text-muted-foreground">
              Works with PDF, Word, text, Markdown and CSV files.
            </p>
          </div>

          <HeroExample />
        </section>

    

        {/* Product screenshot slot */}
        <section
          aria-label="Product screenshot"
          className="mx-auto w-full max-w-6xl px-6 pb-24"
        >
          <div className="overflow-hidden rounded-2xl border border-border bg-card p-2 shadow-lg shadow-brand/10">
            <div className="aspect-[1874/898] w-full overflow-hidden rounded-xl">
              <SiteImage name="productScreenshot" />
            </div>
          </div>
        </section>


        {/* Features */}
        <section
          id="features"
          aria-labelledby="features-title"
          className="border-y border-border bg-muted/50"
        >
          <div className="mx-auto w-full max-w-6xl px-6 py-24">
            <div className="max-w-3xl">
              <h2
                id="features-title"
                className="font-serif text-3xl font-medium tracking-tight md:text-4xl"
              >
                Built for the questions your team asks every day
              </h2>
              <p className="mt-4 text-muted-foreground">
                Less time hunting through shared drives. More answers you can
                trust because you can check them.
              </p>
            </div>
            <ul className="mt-12 grid gap-4 md:grid-cols-6">
              {FEATURES.map(({ icon: Icon, visual, title, body }, i) => (
                <li
                  key={title}
                  className={`flex flex-col overflow-hidden rounded-2xl border border-border bg-card ${
                    i === 0
                      ? "md:col-span-4"
                      : i === 5
                        ? "md:col-span-6 md:flex-row md:items-center"
                        : "md:col-span-2"
                  }`}
                >
                  <div
                    aria-hidden
                    className={`relative flex items-center justify-center overflow-hidden border-b border-border bg-background p-5 ${
                      i === 5
                        ? "md:w-1/2 md:self-stretch md:border-b-0 md:border-r"
                        : "min-h-40 flex-1"
                    }`}
                  >
                    <SiteBackground name={CARD_BACKGROUNDS[visual]} />
                    <div
                      className={
                        hasBackground(CARD_BACKGROUNDS[visual])
                          ? "relative rounded-xl bg-card/35 p-4 backdrop-blur-[3px]"
                          : "relative"
                      }
                    >
                      <FeatureVisual kind={visual} />
                    </div>
                  </div>
                  <div className="p-6">
                    <h3 className="flex items-center gap-2 font-medium">
                      <Icon
                        className="size-4 shrink-0 text-accent"
                        aria-hidden
                      />
                      {title}
                    </h3>
                    <p className="mt-2 text-muted-foreground">{body}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Two image-led blocks */}
        <section
          aria-label="More about AERA"
          className="mx-auto grid w-full max-w-6xl gap-6 px-6 py-24 md:grid-cols-2"
        >
          <div className="flex flex-col gap-4">
            <div className="aspect-[3/2] overflow-hidden rounded-2xl">
              <SiteImage name="featureAnalysis" />
            </div>
            <h3 className="font-serif text-2xl font-medium">
              Compare two versions in seconds
            </h3>
            <p className="text-muted-foreground">
              Put the old and new policy side by side. AERA lists what changed
              and cites both documents for each difference.
            </p>
          </div>
          <div className="flex flex-col gap-4 md:mt-16">
            <div className="aspect-[4/3] overflow-hidden rounded-2xl md:aspect-[3/2]">
              <SiteImage name="featureTeam" />
            </div>
            <h3 className="font-serif text-2xl font-medium">
              One knowledge base, every teammate
            </h3>
            <p className="text-muted-foreground">
              Invite colleagues by email, give each a role, and let them ask for
              themselves instead of asking you.
            </p>
          </div>
        </section>

        {/* How it works */}
        <section
          id="how-it-works"
          aria-labelledby="how-title"
          className="border-y border-border bg-card"
        >
          <div className="mx-auto w-full max-w-6xl px-6 py-24">
            <h2
              id="how-title"
              className="max-w-2xl font-serif text-3xl font-medium tracking-tight md:text-4xl"
            >
              From a folder of files to a checked answer in three steps
            </h2>
            <ol className="relative mt-14 grid gap-12 md:grid-cols-3 md:gap-8">
              {STEPS.map((step, i) => (
                <li key={step.title} className="relative">
                  {i < STEPS.length - 1 ? (
                    <span
                      aria-hidden
                      className="absolute left-16 top-6 hidden w-[calc(100%-2rem)] border-t-2 border-dashed border-border md:block"
                    />
                  ) : null}
                  <span className="relative flex size-12 items-center justify-center rounded-full border-2 border-accent bg-card font-serif text-xl font-semibold text-accent">
                    <span className="sr-only">Step </span>
                    {i + 1}
                  </span>
                  <h3 className="mt-5 text-lg font-medium">{step.title}</h3>
                  <p className="mt-2 text-muted-foreground">{step.body}</p>
                  <div
                    aria-hidden
                    className="mt-5 rounded-xl border border-border bg-background p-4"
                  >
                    <StepVisual index={i} />
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Use cases */}
        <section
          id="use-cases"
          aria-labelledby="cases-title"
          className="mx-auto grid w-full max-w-6xl gap-12 px-6 py-24 lg:grid-cols-2 lg:items-center"
        >
          <div>
            <h2
              id="cases-title"
              className="font-serif text-3xl font-medium tracking-tight md:text-4xl"
            >
              For any team that works from documents
            </h2>
            <ul className="mt-10 space-y-5">
              {USE_CASES.map((c, i) => (
                <li
                  key={c.team}
                  className={i % 2 === 1 ? "md:ml-12" : "md:mr-12"}
                >
                  <p className="mb-1.5 pl-1 text-sm font-medium text-accent">
                    {c.team}
                  </p>
                  <p className="rounded-2xl rounded-tl-md border border-border bg-card px-5 py-4 font-serif text-lg leading-snug">
                    &ldquo;{c.question}&rdquo;
                  </p>
                </li>
              ))}
            </ul>
          </div>
          <div className="aspect-[4/3] lg:aspect-auto">
            <SiteImage name="useCases" className="lg:min-h-96" />
          </div>
        </section>

        {/* Security */}
        <section
          id="security"
          aria-labelledby="security-title"
          className="bg-brand text-brand-foreground"
        >
          <div className="mx-auto w-full max-w-6xl px-6 py-24">
            <h2
              id="security-title"
              className="max-w-2xl font-serif text-3xl font-medium tracking-tight md:text-4xl"
            >
              Your documents stay yours
            </h2>
            <p className="mt-4 max-w-2xl text-brand-foreground/80">
              Access is enforced on the server, not just hidden in the
              interface. This is what AERA does, and what it doesn&apos;t.
            </p>
            <ul className="mt-12 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
              {SECURITY.map(({ icon: Icon, text }) => (
                <li
                  key={text}
                  className="rounded-2xl border border-brand-foreground/15 bg-brand-foreground/5 p-6"
                >
                  <Icon className="size-6 text-[#3dd6b5]" aria-hidden />
                  <p className="mt-4">{text}</p>
                </li>
              ))}
            </ul>
            <p className="mt-10 max-w-2xl text-sm text-brand-foreground/70">
              AERA does not act on its own. Anything with consequences waits for
              a person to approve it.
            </p>
          </div>
        </section>

        {/* FAQ */}
        <section
          id="faq"
          aria-labelledby="faq-title"
          className="mx-auto w-full max-w-3xl px-6 py-24"
        >
          <h2
            id="faq-title"
            className="font-serif text-3xl font-medium tracking-tight md:text-4xl"
          >
            Questions and answers
          </h2>
          <div className="mt-8 divide-y divide-border border-y border-border">
            {FAQ.map((item) => (
              <details key={item.q} className="group py-5">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 font-medium">
                  {item.q}
                  <span
                    aria-hidden
                    className="text-xl leading-none text-muted-foreground transition-transform group-open:rotate-45"
                  >
                    +
                  </span>
                </summary>
                <p className="mt-3 text-muted-foreground">{item.a}</p>
              </details>
            ))}
          </div>
        </section>

        {/* Closing call to action */}
        <section className="mx-auto w-full max-w-6xl px-6 pb-24">
          <div className="rounded-2xl border border-border bg-card px-8 py-14 text-center md:px-16">
            <h2 className="mx-auto max-w-2xl font-serif text-3xl font-medium tracking-tight md:text-4xl">
              Start with one document and one question
            </h2>
            <p className="mx-auto mt-4 max-w-xl text-muted-foreground">
              Create a workspace, upload a policy, and ask it something. You
              will see the sources in under a minute.
            </p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <Link href="/register" className={buttonVariants({ size: "lg" })}>
                Create your workspace
              </Link>
              <Link
                href="/login"
                className={buttonVariants({ variant: "outline", size: "lg" })}
              >
                Sign in
              </Link>
            </div>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}

/** An illustration of the core promise. Clearly labelled as an example, not live data. */
function HeroExample() {
  return (
    <figure
      aria-label="Example answer with a cited source"
      className="relative mx-auto w-full max-w-xl pb-6 lg:max-w-none"
    >
      <div
        aria-hidden
        className="absolute inset-0 translate-x-3 translate-y-3 rounded-3xl border border-border bg-muted"
      />
      <div className="relative rounded-3xl border border-border bg-card shadow-lg shadow-brand/10">
        <div className="flex items-center justify-between px-6 pt-5 text-xs text-muted-foreground">
          <span className="rounded-full bg-muted px-2.5 py-1 font-medium">
            Example
          </span>
          <span>HR workspace</span>
        </div>
        <div className="space-y-4 p-6">
          <p className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-sm text-accent-foreground">
            How many leave days can I carry over to next year?
          </p>
          <p className="max-w-[92%] text-[0.95rem] leading-relaxed">
            You can carry over up to <strong>5 unused days</strong>. Days that
            are not used by 31 March expire{" "}
            <span className="rounded bg-accent/15 px-1 font-medium text-accent">
              [1]
            </span>
            .
          </p>
        </div>
      </div>

      <div className="relative z-10 -mt-1 ml-6 -rotate-1 rounded-2xl border border-border bg-background p-5 shadow-xl shadow-brand/15 sm:ml-12">
        <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <FileText className="size-4 text-accent" aria-hidden />
          <span>
            <span className="text-accent">[1]</span> Leave policy.pdf, page 4
          </span>
        </p>
        <blockquote className="mt-3 font-serif text-base leading-relaxed">
          &ldquo;Employees may{" "}
          <span className="cited-mark sweep px-0.5">
            carry over up to 5 unused annual leave days
          </span>{" "}
          into the following year. Carried-over days expire on 31 March.&rdquo;
        </blockquote>
      </div>

      <div className="relative z-10 -mt-3 ml-auto mr-4 flex w-fit items-center gap-2 rounded-full border border-border bg-card px-4 py-2 text-xs shadow-md sm:mr-8">
        <SearchX className="size-4 text-muted-foreground" aria-hidden />
        <span className="text-muted-foreground">
          Not in the documents? AERA says so.
        </span>
      </div>

      <figcaption className="mt-5 text-center text-xs text-muted-foreground">
        An example of how AERA shows the passage behind an answer.
      </figcaption>
    </figure>
  );
}

function Pill({
  children,
  tone = "muted",
}: {
  children: React.ReactNode;
  tone?: "muted" | "accent";
}) {
  return (
    <span
      className={`rounded-full px-2.5 py-1 text-xs font-medium ${tone === "accent" ? "bg-accent/15 text-accent" : "bg-muted text-muted-foreground"}`}
    >
      {children}
    </span>
  );
}

/** Small decorative pictures of what each feature looks like. Shapes only: no figures or statistics. */
function FeatureVisual({
  kind,
}: {
  kind: (typeof FEATURES)[number]["visual"];
}) {
  switch (kind) {
    case "answer":
      return (
        <div className="w-full max-w-md space-y-3 text-sm">
          <p>
            Up to <strong>5 unused days</strong> carry over{" "}
            <Pill tone="accent">1</Pill>
          </p>
          <p className="rounded-lg border border-border bg-card/60 p-3 font-serif text-[13px] leading-relaxed">
            <span className="cited-mark px-0.5">
              carry over up to 5 unused annual leave days
            </span>{" "}
            into the following year
          </p>
        </div>
      );
    case "diff":
      return (
        <div className="w-full max-w-xs space-y-2 text-sm">
          <p className="flex items-center gap-2 rounded-md bg-danger/10 px-3 py-1.5 line-through decoration-danger/60">
            <span className="text-xs text-muted-foreground no-underline">
              Old
            </span>{" "}
            Notice period: 30 days
          </p>
          <p className="flex items-center gap-2 rounded-md bg-success/15 px-3 py-1.5">
            <span className="text-xs text-muted-foreground">New</span> Notice
            period: 60 days
          </p>
        </div>
      );
    case "approve":
      return (
        <div className="w-full max-w-xs rounded-lg border border-border bg-card/60 p-3">
          <div className="h-2 w-3/4 rounded bg-muted" />
          <div className="mt-2 h-2 w-1/2 rounded bg-muted" />
          <div className="mt-4 flex gap-2">
            <span className="rounded-md bg-accent px-3 py-1 text-xs font-medium text-accent-foreground">
              Approve
            </span>
            <span className="rounded-md border border-border px-3 py-1 text-xs">
              Reject
            </span>
          </div>
        </div>
      );
    case "spaces":
      return (
        <div className="flex flex-wrap justify-center gap-2">
          {["HR", "IT", "Finance"].map((t) => (
            <span
              key={t}
              className="flex items-center gap-2 rounded-lg border border-border bg-card/60 px-3 py-2 text-sm font-medium"
            >
              <span className="size-2 rounded-full bg-accent" /> {t}
            </span>
          ))}
        </div>
      );
    case "bars":
      return (
        <div className="flex h-20 items-end gap-2">
          {[40, 65, 50, 85, 60, 95, 70].map((h, i) => (
            <span
              key={i}
              className="w-4 rounded-t bg-accent/70"
              style={{ height: `${h}%` }}
            />
          ))}
        </div>
      );
    case "export":
      return (
        <div className="flex flex-wrap justify-center gap-3">
          {["Summary.docx", "Summary.md"].map((f) => (
            <span
              key={f}
              className="flex items-center gap-2 rounded-lg border border-border bg-card/60 px-4 py-3 text-sm"
            >
              <FileText className="size-4 text-accent" /> {f}
            </span>
          ))}
        </div>
      );
  }
}

function StepVisual({ index }: { index: number }) {
  if (index === 0)
    return (
      <div className="flex flex-wrap gap-2">
        {["PDF", "DOCX", "TXT", "MD", "CSV"].map((t) => (
          <Pill key={t}>{t}</Pill>
        ))}
      </div>
    );
  if (index === 1)
    return (
      <div className="flex items-center justify-between gap-3 rounded-lg border border-border bg-card py-2 pl-3 pr-2 text-sm text-muted-foreground">
        How many leave days carry over?
        <span className="flex size-7 items-center justify-center rounded-md bg-accent text-accent-foreground">
          <SendHorizontal className="size-4" />
        </span>
      </div>
    );
  return (
    <p className="flex items-center gap-2 text-sm">
      <Pill tone="accent">1</Pill> Leave policy.pdf, page 4
    </p>
  );
}
