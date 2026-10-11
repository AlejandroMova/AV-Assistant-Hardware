import { apiGet } from "@/lib/api";
import { RdError, RdHeader, RdPage } from "@/components/rd";
import { AnalyticsView } from "./view";

export const dynamic = "force-dynamic";

// M7 — nivel admin, con gating de M6 (analytics_basic/analytics_advanced). Reusa
// GET /api/stores (M3, catalog_routes.py) para la lista de tiendas del usuario.
type Store = { id: string; name: string; tenant: string };

export default async function AnaliticaPage() {
  let stores: Store[] = [];
  let error = "";
  try {
    stores = await apiGet<Store[]>("/api/stores");
  } catch (e) {
    error = String(e);
  }

  return (
    <RdPage wide>
      {error ? (
        <>
          <RdHeader title="Analítica" />
          <RdError>{error}</RdError>
        </>
      ) : (
        <AnalyticsView stores={stores} />
      )}
    </RdPage>
  );
}
