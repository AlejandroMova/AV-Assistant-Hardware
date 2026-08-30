import { apiGet } from "@/lib/api";
import { SupportButton } from "./support-button";

// M8 — el botón de soporte vive en este layout, no en cada page.tsx, para que
// /admin, /admin/catalogo, /admin/marca y /admin/analitica lo hereden solos.
// Nivel admin únicamente: el superadmin ES el soporte (altavision), no necesita
// contactarse a sí mismo — ver PLAN-DASHBOARD.md M8.
type Me = { tenant: string | null };
type Store = { name: string };

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  let tenant: string | null = null;
  let stores: Store[] = [];
  try {
    const me = await apiGet<Me>("/api/me");
    tenant = me.tenant;
    if (tenant) stores = await apiGet<Store[]>("/api/stores");
  } catch {
    // Sin /api/me (backend caído, sesión vencida) el botón sigue montado,
    // solo sin prellenar quién escribe — no bloquea el resto del panel.
  }

  return (
    <>
      {children}
      <SupportButton tenant={tenant} storeNames={stores.map((s) => s.name)} />
    </>
  );
}
