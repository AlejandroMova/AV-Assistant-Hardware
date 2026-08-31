"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

// `icon` va como elemento ya renderizado (JSX), no como referencia al componente:
// un Server Component (los layouts) no puede pasarle una función a un Client
// Component a través de props — sí puede pasarle un elemento React.
export type NavItem = { href: string; label: string; icon: ReactNode };

// M10 (redo) — nav lateral de /admin y /superadmin, restilado al lenguaje visual
// de AV-Platform/frontend/src/components/layout/Sidebar.jsx (NavItem): pill con
// gradiente verde→azul de marca cuando está activo, texto/ícono en currentColor
// así que no hace falta reclonar el ícono por variante. Un solo componente
// cliente que ve TODA la lista de items para decidir el activo por prefijo más
// largo — así "/superadmin" no se queda resaltado al entrar a "/superadmin/qr",
// y "/superadmin/<tid>" (sin item propio, es un drill-down) resalta "Tenants".
export function SidebarNav({ items }: { items: NavItem[] }) {
  const pathname = usePathname();
  const activeHref = items
    .filter((i) => pathname === i.href || pathname.startsWith(`${i.href}/`))
    .sort((a, b) => b.href.length - a.href.length)[0]?.href;

  return (
    <nav className="flex flex-col gap-0.5">
      {items.map(({ href, label, icon }) => {
        const active = href === activeHref;
        return (
          <Link
            key={href}
            href={href}
            className={cn(
              "group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-all duration-150",
              active
                ? "bg-gradient-to-br from-[#2edaa6] to-accent-600 text-white"
                : "text-muted-foreground hover:bg-accent hover:text-foreground",
            )}
          >
            {icon}
            <span className="flex-1 truncate">{label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
