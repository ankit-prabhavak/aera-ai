"use client";

import { FolderOpen, LayoutDashboard, LogOut, Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import * as React from "react";

import { useAuth } from "@/components/auth-provider";
import { Brand } from "@/components/brand";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { VerifyEmailBanner } from "@/components/verify-email-banner";
import { api } from "@/lib/api";
import type { Page, Workspace } from "@/lib/types";
import { cn } from "@/lib/utils";

function initials(name: string, email: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : (parts[0] ?? email).slice(0, 2);
  return letters.toUpperCase();
}

function NavLink({ href, active, children }: { href: string; active: boolean; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
        active ? "bg-accent/10 font-medium text-accent" : "text-muted-foreground hover:bg-muted hover:text-foreground",
      )}
    >
      {children}
    </Link>
  );
}

function SidebarContent({ workspaces }: { workspaces: Workspace[] | null }) {
  const pathname = usePathname();
  const { user, logout } = useAuth();
  const router = useRouter();
  if (!user) return null;
  return (
    <div className="flex h-full flex-col">
      <div className="px-5 py-5">
        <Brand href="/dashboard" />
      </div>
      <nav aria-label="Main" className="flex-1 space-y-6 overflow-y-auto px-3 pb-4">
        <NavLink href="/dashboard" active={pathname === "/dashboard"}>
          <LayoutDashboard className="size-4" aria-hidden />
          Dashboard
        </NavLink>
        <div className="space-y-1">
          <p className="px-3 pb-1 text-xs font-medium text-muted-foreground">Workspaces</p>
          {workspaces === null ? <p className="px-3 text-sm text-muted-foreground">Loading...</p> : null}
          {workspaces?.length === 0 ? <p className="px-3 text-sm text-muted-foreground">No workspaces yet.</p> : null}
          {workspaces?.map((ws) => (
            <NavLink key={ws.id} href={`/workspaces/${ws.id}`} active={pathname.startsWith(`/workspaces/${ws.id}`)}>
              <FolderOpen className="size-4 shrink-0" aria-hidden />
              <span className="truncate">{ws.name}</span>
            </NavLink>
          ))}
        </div>
      </nav>
      <div className="border-t border-border p-3">
        <div className="flex items-center gap-3 px-2 py-2">
          <span
            aria-hidden
            className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand text-sm font-medium text-brand-foreground"
          >
            {initials(user.full_name, user.email)}
          </span>
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{user.full_name}</p>
            <p className="truncate text-xs text-muted-foreground">{user.email}</p>
          </div>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="mt-1 w-full justify-start"
          onClick={async () => {
            await logout();
            router.replace("/login");
          }}
        >
          <LogOut className="size-4" aria-hidden />
          Sign out
        </Button>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [workspaces, setWorkspaces] = React.useState<Workspace[] | null>(null);
  const [drawerFor, setDrawerFor] = React.useState<string | null>(null);
  const drawerOpen = drawerFor === pathname; // navigating closes the drawer

  React.useEffect(() => {
    let cancelled = false;
    api<Page<Workspace>>("/workspaces?limit=100")
      .then((page) => {
        if (!cancelled) setWorkspaces(page.items);
      })
      .catch(() => {
        if (!cancelled) setWorkspaces([]);
      });
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[16rem_minmax(0,1fr)]">
      <aside className="sticky top-0 hidden h-screen border-r border-border bg-card lg:block">
        <SidebarContent workspaces={workspaces} />
      </aside>

      {drawerOpen ? (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button
            type="button"
            aria-label="Close menu"
            className="absolute inset-0 bg-foreground/40"
            onClick={() => setDrawerFor(null)}
          />
          <aside className="relative h-full w-72 max-w-[85vw] border-r border-border bg-card shadow-xl">
            <SidebarContent workspaces={workspaces} />
          </aside>
        </div>
      ) : null}

      <div className="flex min-h-screen min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-2 border-b border-border bg-background/90 px-4 backdrop-blur sm:px-6">
          <div className="flex items-center gap-2 lg:hidden">
            <Button variant="ghost" size="sm" aria-label="Open menu" onClick={() => setDrawerFor(pathname)}>
              {drawerOpen ? <X className="size-5" /> : <Menu className="size-5" />}
            </Button>
            <Brand href="/dashboard" />
          </div>
          <div className="ml-auto">
            <ThemeToggle />
          </div>
        </header>
        <VerifyEmailBanner />
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">{children}</main>
        <footer className="border-t border-border px-4 py-4 text-xs text-muted-foreground sm:px-6">
          <div className="mx-auto flex max-w-6xl flex-wrap justify-between gap-2">
            <span>© {new Date().getFullYear()} AERA</span>
          </div>
        </footer>
      </div>
    </div>
  );
}
