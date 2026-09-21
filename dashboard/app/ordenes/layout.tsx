import { redirect } from "next/navigation";
import { ClipboardList } from "lucide-react";
import { apiGet, landingPath } from "@/lib/api";
import { DashboardShell } from "@/components/dashboard-shell";

// Panel del empleado (rol "user"): un solo destino, el tablero de órdenes.
// Espejo de app/quotes/layout.tsx pero para el tercer rol.
type Me = { email: string; role: string };

const ICON = "h-[17px] w-[17px] shrink-0";
const NAV = [{ href: "/ordenes", label: "Órdenes", icon: <ClipboardList className={ICON} /> }];

export default async function OrdenesLayout({ children }: { children: React.ReactNode }) {
  let email = "";
  let role = "";
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    role = me.role;
  } catch {
    // Sin /api/me el shell sigue montado, solo sin email prellenado — el
    // backend gatea cada ruta igual (mismo criterio que el resto de layouts).
  }

  // admin/superadmin que entren directo a /ordenes se van a su panel real;
  // si /api/me falló, role === "" y se deja pasar.
  if (role && role !== "user") redirect(await landingPath());

  return (
    <DashboardShell role="admin" groupLabel="Órdenes" items={NAV} userEmail={email} userRole={role}>
      {children}
    </DashboardShell>
  );
}
