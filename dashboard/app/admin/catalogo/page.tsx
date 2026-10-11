import Link from "next/link";
import { Image as ImageIcon, Package } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { CatalogoView, type CatalogStore } from "./view";

export const dynamic = "force-dynamic";

// M3 — nivel admin. Una tarjeta por tienda: estado del catálogo + subir CSV.
// El CSV no se guarda: se parsea a filas de catalog_items y se tira.
// La vista en sí vive en ./view.tsx (M9 post-M10): la reusa /superadmin/[tid]/catalogo.

export default async function CatalogoPage() {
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
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Catálogo</h1>
        <Link href="/admin/catalogo/fotos" className="ml-auto inline-flex items-center gap-1.5 text-sm text-primary hover:underline">
          <ImageIcon className="h-4 w-4" /> Fotos de productos
        </Link>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && <CatalogoView stores={stores} />}
    </div>
  );
}
