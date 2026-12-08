import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import type { Metadata } from "next";

import { AuthProvider } from "@/components/auth-provider";

import "./globals.css";

// Self-hosted via the `geist` package so builds never depend on fonts.googleapis.com.
const geistSans = GeistSans;
const geistMono = GeistMono;

export const metadata: Metadata = {
  title: "AERA - Assistant for Quick Response and Action",
  description: "Enterprise knowledge intelligence: grounded answers, document analysis and approved actions.",
};

// Every page renders per request so Next can stamp the CSP nonce (proxy.ts) on its inline scripts.
// The pages are client-driven behind a login, so nothing is lost by not prerendering them.
export const dynamic = "force-dynamic";

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`} suppressHydrationWarning>
      <head>
        {/* Static file (not inline) so the CSP needs no hash for it; applies a saved theme before first paint. */}
        {/* eslint-disable-next-line @next/next/no-sync-scripts */}
        <script src="/theme-init.js" />
      </head>
      <body className="min-h-full flex flex-col">
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
