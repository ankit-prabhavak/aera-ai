import * as React from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { cn } from "@/lib/utils";

// Models often write "<br>" inside table cells. Raw HTML is never rendered, so it is swapped for a
// private marker here and turned into a real line break below.
const BREAK = "";

function withBreaks(children: React.ReactNode): React.ReactNode {
  return React.Children.map(children, (child) => {
    if (typeof child !== "string" || !child.includes(BREAK)) return child;
    return child.split(BREAK).map((part, i) => (
      <React.Fragment key={i}>
        {i > 0 ? <br /> : null}
        {part}
      </React.Fragment>
    ));
  });
}

// Links and images are not rendered: the API already strips them from answers, and an AI answer
// must never load remote content or send the reader somewhere unexpected.
const components: Components = {
  p: ({ children }) => <p>{withBreaks(children)}</p>,
  li: ({ children }) => <li>{withBreaks(children)}</li>,
  td: ({ children }) => <td className="border border-border px-3 py-2 align-top">{withBreaks(children)}</td>,
  th: ({ children }) => (
    <th className="border border-border bg-muted px-3 py-2 text-left align-top font-medium">{withBreaks(children)}</th>
  ),
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">{children}</table>
    </div>
  ),
  ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="list-decimal space-y-1 pl-5">{children}</ol>,
  h1: ({ children }) => <h3 className="font-serif text-xl font-medium">{children}</h3>,
  h2: ({ children }) => <h3 className="font-serif text-xl font-medium">{children}</h3>,
  h3: ({ children }) => <h4 className="text-base font-semibold">{children}</h4>,
  h4: ({ children }) => <h4 className="text-base font-semibold">{children}</h4>,
  code: ({ children }) => <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">{children}</code>,
  pre: ({ children }) => <pre className="overflow-x-auto rounded-lg bg-muted p-3 text-sm">{children}</pre>,
  blockquote: ({ children }) => <blockquote className="border-l-2 border-border pl-3 text-muted-foreground">{children}</blockquote>,
  a: ({ children }) => <span>{children}</span>,
  img: () => null,
};

export function Markdown({ text, className }: { text: string; className?: string }) {
  return (
    <div className={cn("space-y-3 break-words", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {text.replace(/<br\s*\/?>/gi, BREAK)}
      </ReactMarkdown>
    </div>
  );
}
