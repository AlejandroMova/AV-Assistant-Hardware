import type { ReactNode } from "react";
import { SidebarNav, type NavItem } from "./nav-link";

// M10 — layout con navegación que reemplaza los <Link> sueltos de cada pantalla
// (PLAN-DASHBOARD.md M10). Un solo shell, parametrizado por rol: /admin usa
// azul marca (navy), /superadmin usa tinta (ink) para separarlos a simple vista.
export function DashboardShell({
  role,
  subtitle,
  items,
  children,
}: {
  role: "admin" | "superadmin";
  subtitle: string;
  items: NavItem[];
  children: ReactNode;
}) {
  const sidebarBg = role === "admin" ? "bg-brand-navy" : "bg-brand-ink";

  return (
    <div className="flex min-h-screen">
      <aside className={`flex w-60 shrink-0 flex-col gap-6 px-4 py-6 ${sidebarBg}`}>
        <div>
          <p className="text-base font-semibold tracking-tight text-white">altavision</p>
          <p className="text-xs text-white/60">{subtitle}</p>
        </div>
        <SidebarNav items={items} />
      </aside>
      <main className="min-w-0 flex-1 bg-background">{children}</main>
    </div>
  );
}
