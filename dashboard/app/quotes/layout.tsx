import { redirect } from "next/navigation";
import { FileText, PlusCircle, Package, Settings } from "lucide-react";
import { apiGet } from "@/lib/api";
import { DashboardShell } from "@/components/dashboard-shell";
import { CreditsBadge } from "./credits-badge";

// Q2 — dashboard del producto de cotizaciones. Mercado US: todo en inglés.
// Mutuamente excluyente con /admin/* (ver el guard espejo en admin/layout.tsx):
// un tenant sin la feature `quoting` nunca ve estas pantallas.
type Me = { email: string; role: string; features: string[]; credits?: number };

const ICON = "h-[17px] w-[17px] shrink-0";
const NAV = [
  { href: "/quotes", label: "Quotes", icon: <FileText className={ICON} /> },
  { href: "/quotes/new", label: "New quote", icon: <PlusCircle className={ICON} /> },
  { href: "/quotes/catalog", label: "Catalog", icon: <Package className={ICON} /> },
  { href: "/quotes/settings", label: "Settings", icon: <Settings className={ICON} /> },
];

export default async function QuotesLayout({ children }: { children: React.ReactNode }) {
  let email = "";
  let role = "";
  let features: string[] = [];
  let credits = 0;
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    role = me.role;
    features = me.features ?? [];
    credits = me.credits ?? 0;
  } catch {
    // Sin /api/me el shell sigue montado, solo sin email/créditos prellenados —
    // mismo criterio que /admin y /superadmin.
  }

  // El superadmin administra créditos desde /superadmin/[tid], no entra aquí.
  if (role === "superadmin") redirect("/superadmin");
  // Un empleado (rol "user") no cotiza — mismo guard que admin/layout.tsx.
  if (role === "user") redirect("/ordenes");
  // Espejo del guard en admin/layout.tsx: un tenant sin `quoting` rebota a /admin.
  // Si /api/me falló, features === [] y se deja pasar (el backend gatea cada ruta).
  if (email && !features.includes("quoting")) redirect("/admin");

  return (
    <DashboardShell
      role="admin"
      groups={[{ title: "Quotes", items: NAV }]}
      userEmail={email}
      userRole={role}
      footerSlot={<CreditsBadge credits={credits} />}
    >
      {children}
    </DashboardShell>
  );
}
