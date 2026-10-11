import { apiGet } from "@/lib/api";
import { RdError, RdHeader, RdPage } from "@/components/rd";
import { RdBack } from "@/components/rd-back";
import { AnalyticsView } from "@/app/admin/analitica/view";

export const dynamic = "force-dynamic";

// M9: "ver el dashboard de cualquier tenant en modo lectura, reusando los
// componentes de M3/M4/M5/M7". AnalyticsView (M7) ya es de solo lectura —
// consulta y exporta CSV, nunca escribe — así que se reusa tal cual, solo con
// la lista de tiendas de ESTE tenant (GET /api/admin/tenants/{tid}/stores, M1)
// en vez de GET /api/stores (que trae las del usuario logueado).
type Tenant = { id: string; name: string; online_enabled: boolean };
type Store = { id: string; name: string; kind: "tienda" | "online" };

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

  const back = <RdBack href={`/superadmin/${tid}`}>{tenant?.name ?? "Tenant"}</RdBack>;
  return (
    <RdPage wide>
      {error ? (
        <>
          <RdHeader back={back} title="Analítica" />
          <RdError>{error}</RdError>
        </>
      ) : (
        <AnalyticsView
          tenantId={tid}
          title={`Analítica${tenant ? ` — ${tenant.name}` : ""}`}
          back={back}
          // El en línea apagado no se mide (su fila sigue existiendo, ver admin_routes.set_online).
          stores={stores
            .filter((s) => s.kind !== "online" || tenant?.online_enabled)
            .map((s) => ({ ...s, tenant: tenant?.name ?? "" }))}
        />
      )}
    </RdPage>
  );
}
