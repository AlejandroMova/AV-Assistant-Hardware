import Link from "next/link";
import { apiGet } from "@/lib/api";
import { AnalyticsView } from "@/app/admin/analitica/view";

export const dynamic = "force-dynamic";

// M9: "ver el dashboard de cualquier tenant en modo lectura, reusando los
// componentes de M3/M4/M5/M7". AnalyticsView (M7) ya es de solo lectura —
// consulta y exporta CSV, nunca escribe — así que se reusa tal cual, solo con
// la lista de tiendas de ESTE tenant (GET /api/admin/tenants/{tid}/stores, M1)
// en vez de GET /api/stores (que trae las del usuario logueado).
type Tenant = { id: string; name: string };
type Store = { id: string; name: string };

export default async function TenantAnalytics({ params }: { params: { tid: string } }) {
  const { tid } = params;
  let tenant: Tenant | null = null;
  let stores: Store[] = [];
  let error = "";
  try {
    [tenant, stores] = await Promise.all([
      apiGet<Tenant>(`/api/admin/tenants/${tid}`),
      apiGet<Store[]>(`/api/admin/tenants/${tid}/stores`),
    ]);
  } catch (e) {
    error = String(e);
  }

  return (
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 1000 }}>
      <Link href={`/superadmin/${tid}`}>← {tenant?.name ?? "Tenant"}</Link>
      <h1>Analítica{tenant ? ` — ${tenant.name}` : ""}</h1>
      {error && <pre style={{ color: "#c00" }}>{error}</pre>}
      {!error && (
        <AnalyticsView stores={stores.map((s) => ({ ...s, tenant: tenant?.name ?? "" }))} />
      )}
    </main>
  );
}
