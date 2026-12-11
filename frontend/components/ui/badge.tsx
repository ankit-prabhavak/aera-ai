import * as React from "react";

import { cn } from "@/lib/utils";

export function Badge({
  className,
  tone = "neutral",
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & { tone?: "neutral" | "accent" | "success" | "danger" }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium",
        tone === "neutral" && "border-border text-muted-foreground",
        tone === "accent" && "border-accent/40 bg-accent/10 text-accent",
        tone === "success" && "border-success/40 bg-success/10 text-success",
        tone === "danger" && "border-danger/40 bg-danger/10 text-danger",
        className,
      )}
      {...props}
    />
  );
}
