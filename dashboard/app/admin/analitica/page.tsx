import { BarChart3 } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <BarChart3 className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Analítica</h1>
      </div>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && <AnalyticsView stores={stores} />}
    </div>
  );
}
