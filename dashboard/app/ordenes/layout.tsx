import { redirect } from "next/navigation";
import { ClipboardList, Globe } from "lucide-react";
import { apiGet, landingPath } from "@/lib/api";
import { DashboardShell } from "@/components/dashboard-shell";
import { OperadorPicker } from "@/components/operador-picker";
import { operadorActual } from "@/components/orders-actions";
import { Recordatorios } from "@/components/recordatorios";

// Panel del empleado (rol "user"): un solo destino, el tablero de órdenes.
// Espejo de app/quotes/layout.tsx pero para el tercer rol.
type Me = { email: string; role: string; features?: string[]; operadores?: string[] };

const ICON = "h-[17px] w-[17px] shrink-0";
const NAV = [{ href: "/ordenes", label: "Órdenes", icon: <ClipboardList className={ICON} /> }];
// M14: con el asistente en línea prendido, también los pedidos en línea (los prepara y envía).
const NAV_EN_LINEA = { href: "/ordenes/en-linea", label: "Pedidos en línea", icon: <Globe className={ICON} /> };

export default async function OrdenesLayout({ children }: { children: React.ReactNode }) {
  let email = "";
  let role = "";
  let features: string[] = [];
  let operadores: string[] = [];
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    role = me.role;
    features = me.features ?? [];
    operadores = me.operadores ?? [];
  } catch {
    // Sin /api/me el shell sigue montado, solo sin email prellenado — el
    // backend gatea cada ruta igual (mismo criterio que el resto de layouts).
  }

  // admin/superadmin que entren directo a /ordenes se van a su panel real;
  // si /api/me falló, role === "" y se deja pasar.
  if (role && role !== "user") redirect(await landingPath());
  // Un nombre que el admin ya renombró o borró cuenta como "sin elegir".
  const actual = await operadorActual();

  return (
    <DashboardShell
      role="admin"
      groups={[{ items: features.includes("online") ? [...NAV, NAV_EN_LINEA] : NAV }]}
      userEmail={email}
      userRole={role}
      userName={operadores.includes(actual) ? actual : ""}
      nameSlot={<OperadorPicker operadores={operadores} actual={operadores.includes(actual) ? actual : ""} />}
    >
      {features.includes("sin_precios") && <Recordatorios href="/ordenes" />}
      {children}
    </DashboardShell>
  );
}
