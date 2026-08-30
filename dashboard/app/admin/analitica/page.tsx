import Link from "next/link";
import { ArrowLeft } from "lucide-react";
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
    <main className="mx-auto max-w-5xl p-8">
      <Link href="/admin" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Panel
      </Link>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight text-brand-ink">Analítica</h1>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && <AnalyticsView stores={stores} />}
    </main>
  );
}
