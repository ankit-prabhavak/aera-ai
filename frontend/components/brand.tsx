import Link from "next/link";

import { cn } from "@/lib/utils";

/**
 * The AERA wordmark: the name set in the serif, with a hand-drawn marker swipe under it, the same
 * yellow marker the product uses to show the passage behind an answer.
 */
export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cn("relative inline-block pb-1.5 font-serif text-2xl font-semibold leading-none tracking-tight", className)}>
      <span aria-hidden>aera</span>
      <span className="sr-only">AERA</span>
      <svg
        aria-hidden
        viewBox="0 0 100 8"
        preserveAspectRatio="none"
        className="absolute bottom-0 left-[-2%] h-[0.28em] w-[104%] text-[#f5c518]"
      >
        <path
          d="M1 5.2C18 2.2 34 6.2 52 3.8S86 3.4 99 4.4"
          fill="none"
          stroke="currentColor"
          strokeWidth="4.2"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </span>
  );
}

export function Brand({ href = "/", className }: { href?: string; className?: string }) {
  return (
    <Link href={href} aria-label="AERA home" className={cn("inline-flex items-center rounded-md", className)}>
      <Wordmark />
    </Link>
  );
}
