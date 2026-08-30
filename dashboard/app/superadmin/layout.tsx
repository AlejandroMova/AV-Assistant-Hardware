import { Building2, QrCode } from "lucide-react";
import { DashboardShell } from "@/components/dashboard-shell";

// M10 — layout con navegación para el árbol /superadmin/*, separado visualmente
// de /admin/* (ver DashboardShell: navy para admin, ink para superadmin).
const ICON = "h-4 w-4 shrink-0";
const NAV = [
  { href: "/superadmin", label: "Tenants", icon: <Building2 className={ICON} /> },
  { href: "/superadmin/qr", label: "QRs", icon: <QrCode className={ICON} /> },
];

export default function SuperadminLayout({ children }: { children: React.ReactNode }) {
  return (
    <DashboardShell role="superadmin" subtitle="altavision" items={NAV}>
      {children}
    </DashboardShell>
  );
}
