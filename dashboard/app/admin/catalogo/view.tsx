import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { UploadForm } from "./upload-form";

// M3, extraído para M9 (post-M10): mismo patrón que AnalyticsView (M7) —
// esta vista es pura presentación sobre `stores`, así /admin/catalogo y
// /superadmin/[tid]/catalogo la reusan tal cual, cada uno con su propio fetch
// (tenant del usuario logueado vs. tenant elegido por el superadmin).
// Multi-tienda: una Card por tienda, cada una con su propio UploadForm — ya
// es como /admin/catalogo resuelve varias sucursales, no hace falta un
// selector nuevo (a diferencia de Analítica, que sí filtra por una sola
// tienda a la vez porque el reporte es por tienda).
export type CatalogStore = {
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

export function CatalogoView({ stores }: { stores: CatalogStore[] }) {
  if (stores.length === 0) {
    return <p className="text-sm text-muted-foreground">No hay tiendas asignadas.</p>;
  }

  return (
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
  );
}
