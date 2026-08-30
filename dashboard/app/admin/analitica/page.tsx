import Link from "next/link";
import { apiGet } from "@/lib/api";
import { AnalyticsView } from "./view";

export const dynamic = "force-dynamic";

// M7 — nivel admin, con gating de M6 (analytics_basic/analytics_advanced). Reusa
// GET /api/stores (M3, catalog_routes.py) para la lista de tiendas del usuario en
// vez de duplicar ese endpoint — "reciclar antes de crear" (CLAUDE.md).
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
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 1000 }}>
      <Link href="/admin">← Panel</Link>
      <h1>Analítica</h1>
      {error && <pre style={{ color: "#c00" }}>{error}</pre>}
      {!error && <AnalyticsView stores={stores} />}
    </main>
  );
}
