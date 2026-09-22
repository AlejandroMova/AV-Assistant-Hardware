import { Package } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { CatalogoView, type CatalogStore } from "@/app/admin/catalogo/view";

export const dynamic = "force-dynamic";

// Q2 — reusa CatalogoView (M3) tal cual: es de donde salen los SKUs/precios/
// imágenes con los que cotiza el agente. Mismo endpoint que /admin/catalogo
// (GET /api/stores, ya scoped al tenant del usuario), solo cambia el wrapper a
// inglés — el mercado de quoting es US.
export default async function QuotesCatalogPage() {
  let stores: CatalogStore[] = [];
  let error = "";
  try {
    stores = await apiGet<CatalogStore[]>("/api/stores");
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Package className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Catalog</h1>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && <CatalogoView stores={stores} lang="en" />}
    </div>
  );
}
