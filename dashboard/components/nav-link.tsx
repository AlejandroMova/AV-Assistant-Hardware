"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

// `icon` va como elemento ya renderizado (JSX), no como referencia al componente:
// un Server Component (los layouts) no puede pasarle una función a un Client
// Component a través de props — sí puede pasarle un elemento React.
export type NavItem = { href: string; label: string; icon: ReactNode };

// M10 — nav lateral de /admin y /superadmin. Un solo componente cliente que ve
// TODA la lista de items para decidir el activo por prefijo más largo — así
// "/superadmin" no se queda resaltado al entrar a "/superadmin/qr", y
// "/superadmin/<tid>" (sin item propio, es un drill-down) resalta "Tenants".
export function SidebarNav({ items }: { items: NavItem[] }) {
  const pathname = usePathname();
  const activeHref = items
    .filter((i) => pathname === i.href || pathname.startsWith(`${i.href}/`))
    .sort((a, b) => b.href.length - a.href.length)[0]?.href;

  return (
    <nav className="flex flex-col gap-1">
      {items.map(({ href, label, icon }) => (
        <Link
          key={href}
          href={href}
          className={cn(
            "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors",
            href === activeHref
              ? "bg-white/10 text-white"
              : "text-white/70 hover:bg-white/5 hover:text-white",
          )}
        >
          {icon}
          {label}
        </Link>
      ))}
    </nav>
  );
}
