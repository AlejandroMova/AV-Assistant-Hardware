import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { CollapsibleSidebar, SidebarNav, type NavItem } from "./nav-link";
import { AvLogo } from "@/components/av-logo";

// Copia 1:1 de la estructura del sidebar de AV-Platform (app.altavision.ai),
// solo restilada al rediseño (handoff/CLAUDE.md "app"): mismo bloque de marca
// (px-4 py-5, logo h-8), mismo nav (px-2 py-3, GroupLabel px-3 mt-4 mb-1.5,
// NavItem px-3 py-2) y mismo footer de usuario (px-3 py-3, avatar h-9). /admin
// y /superadmin comparten el shell; solo cambia el label del grupo y el
// contenido del nav. El sidebar es el único bloque grande en navy — el resto
// del dashboard es blanco (ver tokens en app/globals.css).
function UserAvatar({ email }: { email: string }) {
  const initials = email ? email.split("@")[0].slice(0, 2).toUpperCase() : "AV";
  return (
    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent-600 text-xs font-bold text-white">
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
  // Contenido opcional entre el nav y el footer de cuenta: el contador de
  // créditos en /quotes y el selector de quién usa la cuenta (OperadorPicker)
  // en /admin y /ordenes. /superadmin no lo pasa.
  footerSlot?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-screen flex-col md:h-screen md:flex-row">
      {/* Brand — px-4 py-5 en desktop, logo horizontal blanco a h-8 (idéntico a
          AV-Platform). En celular el aside es barra de arriba con ☰ (ver
          CollapsibleSidebar). */}
      <CollapsibleSidebar
        brand={<AvLogo style={{ fontSize: 24 }} />}
      >

        {/* Nav */}
        <nav className="flex flex-1 flex-col overflow-y-auto px-2 py-3">
          <div className="mb-1.5 mt-4 px-3 font-mono text-[10px] font-semibold uppercase tracking-wider text-accent-400">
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
            className="flex shrink-0 items-center gap-3 border-t border-navy-600 px-3 py-3 hover:bg-navy-700"
          >
            <UserAvatar email={userEmail} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-white">{userEmail || "Usuario"}</p>
              <p className="truncate font-mono text-[10px] font-semibold uppercase tracking-wider text-accent-400">
                {userRole || role}
              </p>
            </div>
            <ChevronRight className="h-4 w-4 shrink-0 text-[#B7BFD4]" />
          </a>
        ) : (
          <div className="flex shrink-0 items-center gap-3 border-t border-navy-600 px-3 py-3">
            <UserAvatar email={userEmail} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-white">{userEmail || "Usuario"}</p>
              <p className="truncate font-mono text-[10px] font-semibold uppercase tracking-wider text-accent-400">
                {userRole || role}
              </p>
            </div>
          </div>
        )}
      </CollapsibleSidebar>
      <main className="min-w-0 flex-1 overflow-y-auto bg-background">{children}</main>
    </div>
  );
}
