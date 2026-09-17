import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { SidebarNav, type NavItem } from "./nav-link";

// M10 — copia 1:1 del sidebar de AV-Platform (app.altavision.ai),
// src/components/layout/SuperAdminSidebar.jsx: mismo bloque de marca (px-4 py-5,
// logo h-8), mismo nav (px-2 py-3, GroupLabel px-3 mt-4 mb-1.5, NavItem px-3 py-2)
// y mismo footer de usuario (px-3 py-3, avatar h-9). /admin y /superadmin
// comparten el shell; solo cambia el label del grupo y el contenido del nav.
function UserAvatar({ email }: { email: string }) {
  const initials = email ? email.split("@")[0].slice(0, 2).toUpperCase() : "AV";
  return (
    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#2edaa6] to-accent-600 text-xs font-bold text-white">
      {initials}
    </div>
  );
}

export function DashboardShell({
  role,
  groupLabel,
  items,
  userEmail,
  userRole,
  footerSlot,
  children,
}: {
  role: "admin" | "superadmin";
  groupLabel: string;
  items: NavItem[];
  userEmail: string;
  userRole: string;
  // Contenido opcional entre el nav y el footer de cuenta — hoy solo lo usa
  // /quotes para el contador de créditos. /admin y /superadmin no lo pasan:
  // cero cambio visual para ellos.
  footerSlot?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-screen">
      <aside className="flex w-64 shrink-0 flex-col border-r border-border bg-background">
        {/* Brand — px-4 py-5, logo horizontal blanco a h-8 (idéntico a AV-Platform). */}
        <div className="flex shrink-0 items-center border-b border-border px-4 py-5">
          <img src="/brand/logo-horizontal-white.svg" alt="altavision" className="h-8 w-auto" />
        </div>

        {/* Nav */}
        <nav className="flex flex-1 flex-col overflow-y-auto px-2 py-3">
          <div className="mb-1.5 mt-4 px-3 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
            {groupLabel}
          </div>
          <SidebarNav items={items} />
        </nav>

        {footerSlot}

        {/* User footer — el Chevron ya insinuaba que era clickeable, pero no
            llevaba a nada. Con Auth0 real, es el único logout de todo el
            dashboard: /api/auth/logout ya está montado por handleAuth() en
            app/api/auth/[auth0]/route.ts, solo faltaba un link hacia él. En
            stub (sin AUTH0_ISSUER_BASE_URL) no hay sesión que cerrar. */}
        {process.env.AUTH0_ISSUER_BASE_URL ? (
          <a
            href="/api/auth/logout"
            className="flex shrink-0 items-center gap-3 border-t border-border px-3 py-3 hover:bg-accent"
          >
            <UserAvatar email={userEmail} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-foreground">{userEmail || "Usuario"}</p>
              <p className="truncate text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                {userRole || role}
              </p>
            </div>
            <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
          </a>
        ) : (
          <div className="flex shrink-0 items-center gap-3 border-t border-border px-3 py-3">
            <UserAvatar email={userEmail} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-foreground">{userEmail || "Usuario"}</p>
              <p className="truncate text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                {userRole || role}
              </p>
            </div>
          </div>
        )}
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto bg-background">{children}</main>
    </div>
  );
}
