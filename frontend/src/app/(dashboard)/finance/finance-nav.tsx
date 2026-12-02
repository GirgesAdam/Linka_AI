"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  { href: "/finance", label: "نظرة عامة" },
  { href: "/finance/vaults", label: "الخزائن", admin: true },
  { href: "/finance/reviews", label: "المراجعات المالية", admin: true },
  { href: "/finance/expenses", label: "المصروفات" },
];

export function FinanceNav({ isAdmin }: { isAdmin: boolean }) {
  const pathname = usePathname();
  return (
    <nav aria-label="أقسام المالية" className="mb-6 flex flex-wrap gap-1 rounded-xl border border-[var(--border)] bg-[var(--surface-2)] p-1">
      {links.filter((link) => !link.admin || isAdmin).map(({ href, label }) => (
        <Link key={href} href={href} aria-current={pathname === href ? "page" : undefined}
          className="rounded-lg px-4 py-2.5 text-sm font-bold text-[var(--muted-strong)] hover:text-[var(--accent-strong)] aria-[current=page]:bg-white aria-[current=page]:text-[var(--accent-strong)] aria-[current=page]:shadow-sm">
          {label}
        </Link>
      ))}
    </nav>
  );
}
