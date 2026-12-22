"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { cx, Select } from "@/components/ui";
import { NAV } from "@/lib/nav";

function Sidebar() {
  const pathname = usePathname();
  const { can, me } = useAuth();
  return (
    <nav className="flex h-full w-60 shrink-0 flex-col overflow-y-auto border-r border-zinc-200 bg-white px-3 py-4">
      <Link href="/overview" className="mb-6 flex items-center gap-2 px-2">
        <span className="grid size-7 place-items-center rounded-md bg-indigo-600 text-xs font-bold text-white">N</span>
        <span className="text-sm font-semibold text-zinc-900">NDR Voice AI</span>
      </Link>
      {NAV.map((group) => {
        const items = group.items.filter(
          (i) => (i.superAdmin ? me?.is_super_admin : true) && (!i.permission || can(i.permission)),
        );
        if (!items.length) return null;
        return (
          <div key={group.title} className="mb-5">
            <p className="mb-1 px-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">{group.title}</p>
            {items.map((item) => {
              const active = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={cx(
                    "flex items-center justify-between rounded-md px-2 py-1.5 text-sm",
                    active ? "bg-indigo-50 font-medium text-indigo-700" : "text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900",
                  )}
                >
                  {item.label}
                  {item.phase && <span className="text-[10px] text-zinc-400">P{item.phase}</span>}
                </Link>
              );
            })}
          </div>
        );
      })}
    </nav>
  );
}

function Topbar() {
  const { me, brandId, setBrandId, currentBrand, logout } = useAuth();
  return (
    <header className="flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-zinc-200 bg-white px-6 py-2">
      <div className="flex items-center gap-3">
        <span className="text-xs text-zinc-500">Brand</span>
        {me && me.brands.length > 0 ? (
          <Select aria-label="Current brand" value={brandId ?? ""} onChange={(e) => setBrandId(e.target.value)}>
            {me.brands.map((b) => (
              <option key={b.brand_id} value={b.brand_id}>
                {b.brand_name}
              </option>
            ))}
          </Select>
        ) : (
          <span className="text-sm text-zinc-400">No brands yet</span>
        )}
        {currentBrand?.role && <span className="whitespace-nowrap text-xs text-zinc-500">· {currentBrand.role.replace("_", " ")}</span>}
        {me?.is_super_admin && (
          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700">super admin</span>
        )}
      </div>
      <div className="flex items-center gap-4">
        <span className="whitespace-nowrap rounded bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
          Mock mode · no real calls
        </span>
        <span className="hidden text-sm text-zinc-700 lg:inline">{me?.email}</span>
        <button onClick={logout} className="whitespace-nowrap text-sm text-zinc-500 hover:text-zinc-900">
          Sign out
        </button>
      </div>
    </header>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
  }, [status, router]);

  // Always render {children} (Next.js instant-navigation validation needs the page segment in the tree).
  // Pages fetch nothing until a brand is selected, which only happens after sign-in.
  const ready = status === "authenticated";
  return (
    <div className="flex h-screen">
      {ready && <Sidebar />}
      <div className="flex min-w-0 flex-1 flex-col">
        {ready && <Topbar />}
        {!ready && <div className="grid flex-1 place-items-center text-sm text-zinc-400">Loading…</div>}
        <main hidden={!ready} className="flex-1 overflow-y-auto px-8 py-6">
          {children}
        </main>
      </div>
    </div>
  );
}
