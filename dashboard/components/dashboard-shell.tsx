import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { CollapsibleSidebar, SidebarNav, type NavGroup } from "./nav-link";
import { AvLogo } from "@/components/av-logo";

// Rediseño 2026-10 (handoff admin): barra lateral navy de 248px con el nav en grupos y, abajo,
// quién usa la cuenta (avatar, nombre o «Sin nombre», correo · rol). /admin, /ordenes,
// /superadmin y /quotes comparten el shell; cambian los grupos y lo que va en los slots.
const ROLES: Record<string, string> = { admin: "Admin", user: "Empleado", superadmin: "Superadmin" };

function initials(name: string, email: string): string {
  if (name.trim()) return name.trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  return email ? email.split("@")[0].slice(0, 2).toUpperCase() : "AV";
}

export function DashboardShell({
  role,
  groups,
  userEmail,
  userRole,
  userName = "",
  footerSlot,
  nameSlot,
  children,
}: {
  role: "admin" | "superadmin";
  groups: NavGroup[];
  userEmail: string;
  userRole: string;
  // Nombre de quien usa la cuenta (el elegido en OperadorPicker); vacío = «Sin nombre».
  userName?: string;
  // Entre el nav y la cuenta: el contador de créditos en /quotes.
  footerSlot?: ReactNode;
  // Debajo de la cuenta: agregar/elegir el nombre (OperadorPicker) en /admin y /ordenes.
  nameSlot?: ReactNode;
  children: ReactNode;
}) {
  const roleLabel = ROLES[userRole || role] ?? userRole ?? role;
  const account = (
    <>
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-rd-green text-[13px] font-bold text-white">
        {initials(userName, userEmail)}
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className={`truncate text-sm font-semibold ${userName ? "text-white" : "text-rd-lav2"}`}>
          {userName || (nameSlot ? "Sin nombre" : userEmail || "Usuario")}
        </span>
        {/* El correo se corta si es largo; el rol siempre se ve. */}
        <span className="flex min-w-0 text-xs text-rd-lav2">
          {(nameSlot || userName) && <span className="truncate">{userEmail}</span>}
          <span className="shrink-0 whitespace-pre">{nameSlot || userName ? " · " : ""}{roleLabel}</span>
        </span>
      </div>
    </>
  );

  return (
    <div className="flex min-h-screen flex-col min-[900px]:h-screen min-[900px]:flex-row">
      <CollapsibleSidebar brand={<AvLogo style={{ fontSize: 22 }} />} items={groups.flatMap((g) => g.items)}>
        <SidebarNav groups={groups} />

        {footerSlot}

        <div className="flex shrink-0 flex-col gap-2.5 border-t border-white/[.08] p-3.5">
          {/* Con Auth0 real la fila de la cuenta es el único logout del dashboard
              (/api/auth/logout lo monta handleAuth() en app/api/auth/[auth0]/route.ts). En stub
              (sin AUTH0_ISSUER_BASE_URL) no hay sesión que cerrar. */}
          {process.env.AUTH0_ISSUER_BASE_URL ? (
            <a href="/api/auth/logout" title="Cerrar sesión" className="-m-1.5 flex items-center gap-2.5 rounded-[9px] p-1.5 hover:bg-white/[.06]">
              {account}
              <ChevronRight className="h-4 w-4 shrink-0 text-rd-lav2" />
            </a>
          ) : (
            <div className="flex items-center gap-2.5">{account}</div>
          )}
          {nameSlot}
        </div>
      </CollapsibleSidebar>
      <main id="main" className="min-w-0 flex-1 overflow-y-auto bg-background">
        {children}
      </main>
    </div>
  );
}
