import { redirect } from "next/navigation";
import { LayoutDashboard, Package, Palette, BarChart3, Printer, ClipboardList, Users2, TicketPercent, Globe, Settings2, Megaphone } from "lucide-react";
import { apiGet } from "@/lib/api";
import { DashboardShell } from "@/components/dashboard-shell";
import { OperadorPicker } from "@/components/operador-picker";
import { operadorActual } from "@/components/orders-actions";
import { SupportButton } from "./support-button";

// M8 — el botón de soporte vive en este layout, no en cada page.tsx, para que
// /admin, /admin/catalogo, /admin/marca y /admin/analitica lo hereden solos.
// Nivel admin únicamente: el superadmin ES el soporte (altavision), no necesita
// contactarse a sí mismo — ver PLAN-DASHBOARD.md M8.
type Me = { email: string; role: string; tenant: string | null; features: string[]; operadores?: string[] };
type Store = { name: string };

const ICON = "h-[17px] w-[17px] shrink-0";
const NAV = [
  { href: "/admin", label: "Panel", icon: <LayoutDashboard className={ICON} /> },
  { href: "/admin/catalogo", label: "Catálogo", icon: <Package className={ICON} /> },
  { href: "/admin/marca", label: "Marca", icon: <Palette className={ICON} /> },
  { href: "/admin/analitica", label: "Analítica", icon: <BarChart3 className={ICON} /> },
  { href: "/admin/impresos", label: "QR y cartel", icon: <Printer className={ICON} /> },
  { href: "/admin/ordenes", label: "Órdenes", icon: <ClipboardList className={ICON} /> },
  { href: "/admin/cupones", label: "Cupones", icon: <TicketPercent className={ICON} /> },
  { href: "/admin/equipo", label: "Equipo", icon: <Users2 className={ICON} /> },
];
// M14 — asistente en línea: solo con la feature "online" (la prende el superadmin por tenant).
const NAV_EN_LINEA = [
  { href: "/admin/en-linea", label: "Pedidos en línea", icon: <Globe className={ICON} /> },
  { href: "/admin/en-linea/campanas", label: "Campañas", icon: <Megaphone className={ICON} /> },
  { href: "/admin/en-linea/configuracion", label: "Configurar en línea", icon: <Settings2 className={ICON} /> },
];

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  let tenant: string | null = null;
  let email = "";
  let role = "";
  let features: string[] = [];
  let stores: Store[] = [];
  let operadores: string[] = [];
  try {
    const me = await apiGet<Me>("/api/me");
    tenant = me.tenant;
    email = me.email;
    role = me.role;
    features = me.features ?? [];
    operadores = me.operadores ?? [];
    if (tenant) stores = await apiGet<Store[]>("/api/stores");
  } catch {
    // Sin /api/me (backend caído, sesión vencida) el botón sigue montado,
    // solo sin prellenar quién escribe — no bloquea el resto del panel.
  }

  // El superadmin nunca administra una tienda desde /admin: su panel es
  // /superadmin/*. Cualquier entrada a /admin/* (login, bookmark, callback de
  // Auth0) lo rebota. Si /api/me falló, role === "" y se deja pasar.
  if (role === "superadmin") redirect("/superadmin");
  // Un empleado (rol "user") solo ve el tablero de órdenes — no tiene acceso
  // a catálogo/marca/analítica (el backend ya lo bloquea con require_admin;
  // esto solo evita que aterrice en una pantalla que le va a dar 403).
  if (role === "user") redirect("/ordenes");

  // Los dos productos son mutuamente excluyentes por plan (plans.py): un tenant
  // de `quoting` no tiene ninguna de las pantallas de este layout (Catálogo/Marca/
  // Analítica del asistente QR) — su panel es /quotes/*. Si /api/me falló,
  // features === [] y se deja pasar (el backend igual gatea cada ruta).
  if (features.includes("quoting") && !features.includes("assistant")) redirect("/quotes");

  // En tiendas chicas el único correo suele ser el del admin: también elige quién lo usa.
  const actual = await operadorActual();

  return (
    <DashboardShell
      role="admin"
      groupLabel="Panel"
      items={[
        // Sin asistente QR (plan "solo en línea") no hay carteles que imprimir.
        ...NAV.filter((i) => i.href !== "/admin/impresos" || features.length === 0 || features.includes("assistant")),
        ...(features.includes("online") ? NAV_EN_LINEA : []),
      ]}
      userEmail={email}
      userRole={role}
      footerSlot={<OperadorPicker operadores={operadores} actual={operadores.includes(actual) ? actual : ""} />}
    >
      {children}
      <SupportButton tenant={tenant} storeNames={stores.map((s) => s.name)} />
    </DashboardShell>
  );
}
