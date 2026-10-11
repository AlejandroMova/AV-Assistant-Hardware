import { redirect } from "next/navigation";
import { BarChart3, Building2, DollarSign, FileText, QrCode } from "lucide-react";
import { apiGet } from "@/lib/api";
import { DashboardShell } from "@/components/dashboard-shell";

// M10 (redo) — layout con navegación para el árbol /superadmin/*. Antes se
// distinguía de /admin/* con un sidebar de otro color (navy vs ink); ahora que
// el sidebar es blanco en ambos (ver DashboardShell), la distinción es el
// label del grupo ("Superadmin") y el nav — mismo criterio que AV-Platform
// (Sidebar.jsx vs SuperAdminSidebar.jsx: mismo componente NavItem, contenido distinto).
type Me = { email: string; role: string };

const ICON = "h-[17px] w-[17px] shrink-0";
const NAV = [
  { href: "/superadmin", label: "Tenants", icon: <Building2 className={ICON} /> },
  { href: "/superadmin/qr", label: "QRs", icon: <QrCode className={ICON} /> },
  { href: "/superadmin/documentos", label: "Fichas técnicas", icon: <FileText className={ICON} /> },
  { href: "/superadmin/costos", label: "Costos", icon: <DollarSign className={ICON} /> },
  { href: "/superadmin/estadisticas", label: "Estadísticas", icon: <BarChart3 className={ICON} /> },
];

export default async function SuperadminLayout({ children }: { children: React.ReactNode }) {
  let email = "";
  let role = "";
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    role = me.role;
  } catch {
    // Igual que /admin: sin /api/me el sidebar sigue montado, solo sin el
    // email/rol prellenados en el footer.
  }

  // Espejo del guard de /admin: un admin que llega a /superadmin/* se va a su
  // panel. Si /api/me falló, role === "" y se deja pasar (el backend igual
  // bloquea /api/admin/* con require_superadmin).
  if (role && role !== "superadmin") redirect("/admin");

  return (
    <DashboardShell
      role="superadmin"
      groups={[{ title: "Superadmin", items: NAV }]}
      userEmail={email}
      userRole={role}
    >
      {children}
    </DashboardShell>
  );
}
