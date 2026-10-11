"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Menu, X } from "lucide-react";
import { cn } from "@/lib/utils";

// `icon` va como elemento ya renderizado (JSX), no como referencia al componente:
// un Server Component (los layouts) no puede pasarle una función a un Client
// Component a través de props — sí puede pasarle un elemento React.
export type NavItem = { href: string; label: string; icon: ReactNode };
// Rediseño 2026-10: el nav va en grupos con título (Ventas, Productos y promos, Ajustes); sin
// título = un grupo suelto (Panel).
export type NavGroup = { title?: string; items: NavItem[] };

// El activo es el de prefijo más largo entre TODOS los items — así "/superadmin" no se queda
// resaltado al entrar a "/superadmin/qr", y "/superadmin/<tid>" (sin item propio, es un
// drill-down) resalta "Tenants".
function activeItem(items: NavItem[], pathname: string): NavItem | undefined {
  return items
    .filter((i) => pathname === i.href || pathname.startsWith(`${i.href}/`))
    .sort((a, b) => b.href.length - a.href.length)[0];
}

// El <aside> del shell. Desde 900px es la barra lateral fija; abajo de eso se esconde y arriba
// queda una barra navy con ≡ y el título de la página; ≡ la abre como cajón con fondo
// semitransparente. Navegar cierra el cajón y regresa el scroll del contenido al inicio.
export function CollapsibleSidebar({
  brand,
  items,
  children,
}: {
  brand: ReactNode;
  items: NavItem[];
  children: ReactNode;
}) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    setOpen(false);
    document.getElementById("main")?.scrollTo(0, 0);
  }, [pathname]);
  const title = activeItem(items, pathname)?.label ?? "";

  return (
    <>
      <div className="sticky top-0 z-10 flex items-center gap-3 bg-rd-navy px-4 py-2.5 font-rd text-white min-[900px]:hidden">
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-label="Abrir menú"
          aria-expanded={open}
          className="flex h-11 w-11 items-center justify-center rounded-[10px] bg-white/10"
        >
          <Menu className="h-5 w-5" />
        </button>
        <span className="truncate text-[17px] font-bold">{title}</span>
      </div>
      {open && (
        <div onClick={() => setOpen(false)} className="fixed inset-0 z-[1010] bg-[rgba(10,14,50,.45)] min-[900px]:hidden" aria-hidden />
      )}
      <aside
        className={cn(
          "z-[1020] flex h-screen w-[248px] shrink-0 flex-col overflow-y-auto bg-rd-navy font-rd text-white",
          "fixed inset-y-0 left-0 min-[900px]:static",
          open ? "flex" : "hidden min-[900px]:flex",
        )}
      >
        <div className="flex shrink-0 items-center justify-between border-b border-white/[.08] p-[22px]">
          {brand}
          <button
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Cerrar menú"
            className="flex h-11 w-11 items-center justify-center rounded-lg bg-white/10 min-[900px]:hidden"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
        {children}
      </aside>
    </>
  );
}

export function SidebarNav({ groups }: { groups: NavGroup[] }) {
  const pathname = usePathname();
  const activeHref = activeItem(groups.flatMap((g) => g.items), pathname)?.href;

  return (
    <nav className="flex flex-1 flex-col gap-4 p-3">
      {groups.map((g, gi) => (
        <div key={gi} className="flex flex-col gap-0.5">
          {g.title && (
            <div className="px-3 py-1.5 text-[11px] font-bold uppercase tracking-[.08em] text-rd-lav">{g.title}</div>
          )}
          {g.items.map(({ href, label, icon }) => {
            const active = href === activeHref;
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "flex min-h-[42px] items-center gap-3 rounded-[9px] px-3 text-[15px] transition-colors",
                  active ? "bg-white/[.12] font-semibold text-white" : "font-medium text-white/85 hover:bg-white/[.06] hover:text-white",
                )}
              >
                {icon}
                <span className="flex-1 truncate">{label}</span>
              </Link>
            );
          })}
        </div>
      ))}
    </nav>
  );
}
