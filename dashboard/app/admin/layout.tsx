import { redirect } from "next/navigation";
import { LayoutDashboard, Package, Palette, BarChart3, Printer, ClipboardList, Users2, TicketPercent, Globe, Settings2, Megaphone, CreditCard } from "lucide-react";
import { apiGet } from "@/lib/api";
import { DashboardShell } from "@/components/dashboard-shell";
import { OperadorPicker } from "@/components/operador-picker";
import { operadorActual } from "@/components/orders-actions";
import { Recordatorios } from "@/components/recordatorios";
import { SupportButton } from "./support-button";

// M8 — el botón de soporte vive en este layout, no en cada page.tsx, para que
// /admin, /admin/catalogo, /admin/marca y /admin/analitica lo hereden solos.
// Nivel admin únicamente: el superadmin ES el soporte (altavision), no necesita
// contactarse a sí mismo — ver PLAN-DASHBOARD.md M8.
type Me = { email: string; role: string; tenant: string | null; features: string[]; operadores?: string[] };
type Store = { name: string };

const ICON = "h-[17px] w-[17px] shrink-0";
const item = (href: string, label: string, icon: React.ReactNode) => ({ href, label, icon });

// Rediseño 2026-10: el nav va en grupos (Ventas, Productos y promos, Ajustes); mismas rutas.
// «Tiendas y en línea» es la antigua «Configurar en línea» (misma ruta): también la ven los
// tenants sin el en línea, porque ahí quedaron la zona horaria, el mapa de pasillos y los
// pedidos de cada sucursal. «Pagos y facturas» es nueva y solo reubica ajustes que ya estaban en Marca.
function navGroups(features: string[]) {
  const online = features.includes("online");
  // Sin asistente QR (plan "solo en línea") no hay carteles que imprimir. Si /api/me falló, features === [].
  const impresos = features.length === 0 || features.includes("assistant");
  return [
    { items: [item("/admin", "Panel", <LayoutDashboard className={ICON} />)] },
    {
      title: "Ventas",
      items: [
        item("/admin/ordenes", "Órdenes", <ClipboardList className={ICON} />),
        // M14 — asistente en línea: solo con la feature "online" (la prende el superadmin por tenant).
        ...(online ? [item("/admin/en-linea", "Pedidos en línea", <Globe className={ICON} />)] : []),
        item("/admin/analitica", "Analítica", <BarChart3 className={ICON} />),
      ],
    },
    {
      title: "Productos y promos",
      items: [
        item("/admin/catalogo", "Catálogo", <Package className={ICON} />),
        item("/admin/cupones", "Cupones", <TicketPercent className={ICON} />),
        ...(online ? [item("/admin/en-linea/campanas", "Campañas", <Megaphone className={ICON} />)] : []),
        ...(impresos ? [item("/admin/impresos", "QR y cartel", <Printer className={ICON} />)] : []),
      ],
    },
    {
      title: "Ajustes",
      items: [
        item("/admin/marca", "Marca", <Palette className={ICON} />),
        item("/admin/en-linea/configuracion", online ? "Tiendas y en línea" : "Tiendas", <Settings2 className={ICON} />),
        item("/admin/pagos", "Pagos y facturas", <CreditCard className={ICON} />),
        item("/admin/equipo", "Equipo", <Users2 className={ICON} />),
      ],
    },
  ];
}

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
      groups={navGroups(features)}
      userEmail={email}
      userRole={role}
      userName={operadores.includes(actual) ? actual : ""}
      nameSlot={<OperadorPicker operadores={operadores} actual={operadores.includes(actual) ? actual : ""} />}
    >
      {features.includes("sin_precios") && <Recordatorios href="/admin/ordenes" />}
      {children}
      <SupportButton tenant={tenant} storeNames={stores.map((s) => s.name)} />
    </DashboardShell>
  );
}
