import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { SidebarNav, type NavItem } from "./nav-link";

// M10 (redo) — layout con navegación, restilado al lenguaje visual de
// AV-Platform/frontend/src/components/layout/{Sidebar,SuperAdminSidebar}.jsx
// (dashboard hermano en producción, app.altavision.ai): sidebar blanco con el
// logo real, grupo de nav con label, y footer de usuario con avatar de
// iniciales + email + rol — antes era un panel navy/ink con texto plano.
// /admin y /superadmin comparten el mismo shell; se distinguen por el label del
// grupo ("Panel" vs "Superadmin") y por el contenido del nav, igual que en
// AV-Platform (dos sidebars distintos, mismo componente NavItem).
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
  subtitle,
  items,
  userEmail,
  userRole,
  children,
}: {
  role: "admin" | "superadmin";
  groupLabel: string;
  subtitle: string;
  items: NavItem[];
  userEmail: string;
  userRole: string;
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-screen">
      <aside className="flex w-64 shrink-0 flex-col border-r border-zinc-200 bg-white">
        <div className="flex shrink-0 flex-col gap-1 border-b border-zinc-200 px-4 py-5">
          {/* Logo real de AV-Platform (app.altavision.ai), no texto plano. */}
          <img src="/brand/logo-horizontal-color.svg" alt="altavision" className="h-7 w-auto" />
          <p className="text-xs text-zinc-500">{subtitle}</p>
        </div>

        <div className="flex-1 overflow-y-auto px-2 py-3">
          <div className="mb-1.5 px-3 text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
            {groupLabel}
          </div>
          <SidebarNav items={items} />
        </div>

        <div className="flex shrink-0 items-center gap-3 border-t border-zinc-200 px-3 py-3">
          <UserAvatar email={userEmail} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-zinc-900">{userEmail || "Usuario"}</p>
            <p className="truncate text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              {userRole || role}
            </p>
          </div>
          <ChevronRight className="h-4 w-4 shrink-0 text-zinc-400" />
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto bg-background">{children}</main>
    </div>
  );
}
