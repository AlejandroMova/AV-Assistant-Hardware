import { LayoutDashboard, Package, Palette, BarChart3 } from "lucide-react";
import { apiGet } from "@/lib/api";
import { DashboardShell } from "@/components/dashboard-shell";
import { SupportButton } from "./support-button";

// M8 — el botón de soporte vive en este layout, no en cada page.tsx, para que
// /admin, /admin/catalogo, /admin/marca y /admin/analitica lo hereden solos.
// Nivel admin únicamente: el superadmin ES el soporte (altavision), no necesita
// contactarse a sí mismo — ver PLAN-DASHBOARD.md M8.
type Me = { email: string; role: string; tenant: string | null };
type Store = { name: string };

const ICON = "h-[17px] w-[17px] shrink-0";
const NAV = [
  { href: "/admin", label: "Panel", icon: <LayoutDashboard className={ICON} /> },
  { href: "/admin/catalogo", label: "Catálogo", icon: <Package className={ICON} /> },
  { href: "/admin/marca", label: "Marca", icon: <Palette className={ICON} /> },
  { href: "/admin/analitica", label: "Analítica", icon: <BarChart3 className={ICON} /> },
];

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  let tenant: string | null = null;
  let email = "";
  let role = "";
  let stores: Store[] = [];
  try {
    const me = await apiGet<Me>("/api/me");
    tenant = me.tenant;
    email = me.email;
    role = me.role;
    if (tenant) stores = await apiGet<Store[]>("/api/stores");
  } catch {
    // Sin /api/me (backend caído, sesión vencida) el botón sigue montado,
    // solo sin prellenar quién escribe — no bloquea el resto del panel.
  }

  return (
    <DashboardShell
      role="admin"
      groupLabel="Panel"
      subtitle={tenant ?? "Panel de tienda"}
      items={NAV}
      userEmail={email}
      userRole={role}
    >
      {children}
      <SupportButton tenant={tenant} storeNames={stores.map((s) => s.name)} />
    </DashboardShell>
  );
}
