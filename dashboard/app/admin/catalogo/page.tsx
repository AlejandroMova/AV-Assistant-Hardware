import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { UploadForm } from "./upload-form";

export const dynamic = "force-dynamic";

// M3 — nivel admin. Una tarjeta por tienda: estado del catálogo + subir CSV.
// El CSV no se guarda: se parsea a filas de catalog_items y se tira.
type Store = {
  id: string;
  name: string;
  location: string | null;
  tenant: string;
  catalog_source: "csv" | "api";
  catalog_updated_at: string | null;
  item_count: number;
};

function hace(iso: string | null): string {
  if (!iso) return "nunca";
  const dias = Math.floor((Date.now() - Date.parse(iso)) / 86_400_000);
  if (dias <= 0) return "hoy";
  if (dias === 1) return "hace 1 día";
  return `hace ${dias} días`;
}

export default async function CatalogoPage() {
  let stores: Store[] = [];
  let error = "";
  try {
    stores = await apiGet<Store[]>("/api/stores");
  } catch (e) {
    error = String(e);
  }

  return (
    <main className="mx-auto max-w-3xl p-8">
      <Link href="/admin" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Panel
      </Link>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight text-brand-ink">Catálogo</h1>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && stores.length === 0 && (
        <p className="text-sm text-muted-foreground">No hay tiendas asignadas a tu cuenta.</p>
      )}

      <div className="flex flex-col gap-5">
        {stores.map((s) => (
          <Card key={s.id}>
            <CardHeader>
              <CardTitle className="text-lg">{s.name}</CardTitle>
              <p className="text-sm text-muted-foreground">
                {s.tenant}
                {s.location ? ` · ${s.location}` : ""}
              </p>
            </CardHeader>
            <CardContent>
              {s.catalog_source === "api" ? (
                <p className="text-sm">
                  Origen: sincronización por API — <b>no configurado</b>.
                </p>
              ) : (
                <p className="text-sm">
                  {s.item_count} productos · subido por CSV {hace(s.catalog_updated_at)}
                </p>
              )}
              <UploadForm storeId={s.id} />
            </CardContent>
          </Card>
        ))}
      </div>
    </main>
  );
}
