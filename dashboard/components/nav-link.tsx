"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Menu, X } from "lucide-react";
import { cn } from "@/lib/utils";

// El <aside> del shell. En desktop (md+) es el sidebar fijo de siempre; en
// celular se vuelve una barra arriba con el logo y un ☰ que despliega el nav y
// el footer de cuenta (`children`). Se cierra solo al cambiar de página. Todo lo
// de celular va sin prefijo y lo de desktop con `md:`, así desktop no cambia.
export function CollapsibleSidebar({ brand, children }: { brand: ReactNode; children: ReactNode }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [pathname]);

  return (
    <aside className="flex w-full shrink-0 flex-col bg-navy-900 md:w-64 md:border-r md:border-navy-600">
      <div className="flex shrink-0 items-center justify-between border-b border-navy-600 px-4 py-3 md:py-5">
        {brand}
        <button
          type="button"
          onClick={() => setOpen(!open)}
          aria-label={open ? "Cerrar menú" : "Abrir menú"}
          aria-expanded={open}
          className="rounded-lg p-1.5 text-white hover:bg-navy-700 md:hidden"
        >
          {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
        </button>
      </div>
      <div className={cn("min-h-0 flex-1 flex-col md:flex", open ? "flex" : "hidden")}>{children}</div>
    </aside>
  );
}

// `icon` va como elemento ya renderizado (JSX), no como referencia al componente:
// un Server Component (los layouts) no puede pasarle una función a un Client
// Component a través de props — sí puede pasarle un elemento React.
export type NavItem = { href: string; label: string; icon: ReactNode };

// Nav lateral de /admin y /superadmin: pill navy-700 sólido cuando está activo
// (el gradiente verde-azul de marca es gráfico — isotipo y botón de enviar del
// chat, nunca interfaz — así que aquí es un color plano, ver handoff/CLAUDE.md
// regla 2), texto/ícono en currentColor así que no hace falta reclonar el
// ícono por variante. Un solo componente cliente que ve TODA la lista de
// items para decidir el activo por prefijo más largo — así "/superadmin" no
// se queda resaltado al entrar a "/superadmin/qr", y "/superadmin/<tid>" (sin
// item propio, es un drill-down) resalta "Tenants".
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
                ? "bg-navy-700 text-white"
                : "text-[#B7BFD4] hover:bg-navy-700 hover:text-white",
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
