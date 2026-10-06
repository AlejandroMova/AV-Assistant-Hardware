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
  kind?: "tienda" | "online"; // M14
};

const LABELS = {
  es: { nunca: "nunca", hoy: "hoy", hace1: "hace 1 día", haceN: (n: number) => `hace ${n} días`,
        noStores: "No hay tiendas asignadas.", origen: "Origen: sincronización por API — ",
        noConfig: "no configurado", items: (n: number) => `${n} productos`, subido: "subido por CSV" },
  en: { nunca: "never", hoy: "today", hace1: "1 day ago", haceN: (n: number) => `${n} days ago`,
        noStores: "No stores assigned.", origen: "Source: API sync — ",
        noConfig: "not configured", items: (n: number) => `${n} products`, subido: "uploaded via CSV" },
};

function hace(iso: string | null, t: typeof LABELS.es): string {
  if (!iso) return t.nunca;
  const dias = Math.floor((Date.now() - Date.parse(iso)) / 86_400_000);
  if (dias <= 0) return t.hoy;
  if (dias === 1) return t.hace1;
  return t.haceN(dias);
}

// lang: CatalogoView es compartida por el producto del asistente (español,
// /admin/catalogo, /superadmin/[tid]/catalogo) y el de quoting (inglés, mercado
// US, /quotes/catalog) — un prop de idioma es más chico que dos componentes.
export function CatalogoView({ stores, lang = "es" }: { stores: CatalogStore[]; lang?: "es" | "en" }) {
  const t = LABELS[lang];
  if (stores.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.noStores}</p>;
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
            {s.kind === "online" && (
              <p className="text-sm text-muted-foreground">
                Catálogo propio del asistente en línea: solo se usa si en «Configurar en línea» elegiste catálogo propio.
              </p>
            )}
          </CardHeader>
          <CardContent>
            {s.catalog_source === "api" ? (
              <p className="text-sm">
                {t.origen}<b>{t.noConfig}</b>.
              </p>
            ) : (
              <p className="text-sm">
                {t.items(s.item_count)} · {t.subido} {hace(s.catalog_updated_at, t)}
              </p>
            )}
            <UploadForm storeId={s.id} lang={lang} />
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
