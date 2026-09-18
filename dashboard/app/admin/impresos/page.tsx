import { Printer } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent } from "@/components/ui/card";

// Vista de solo lectura. El QR y el cartel default se generan solos
// (poster_gen.regenerate_posters_for_tenant, disparado por branding_routes
// cada vez que cambia logo/color en /admin/marca); el superadmin sigue
// pudiendo subir a mano en /superadmin/qr para tamaños/idiomas especiales —
// esos caen en "Otros carteles" abajo. Reusa GET /api/stores (ya trae
// `assets`, mismo endpoint de /admin/catalogo y /admin/marca) en vez de un
// endpoint propio.
type Asset = { id: string; kind: "qr" | "poster"; label: string | null; url: string; created_at: string };
type Store = { id: string; name: string; assets: Asset[] };

export const dynamic = "force-dynamic";

// Los carteles automáticos se etiquetan "Auto · <variante> · <fecha>" en
// poster_gen.py — si ese formato cambia ahí, cambia aquí también.
const AUTO_LABEL_RE = /^Auto · (.+) · \d{4}-\d{2}-\d{2}$/;

function fecha(iso: string) {
  return new Date(iso).toLocaleDateString("es-MX", { year: "numeric", month: "short", day: "numeric" });
}

function AssetList({ items }: { items: Asset[] }) {
  if (items.length === 0) return <span className="text-muted-foreground">aún no disponible</span>;
  return (
    <span className="inline-flex flex-wrap gap-x-3">
      {items.map((a) => (
        <a key={a.id} href={a.url} target="_blank" rel="noreferrer" className="text-primary hover:underline">
          {a.label || "descargar"}
        </a>
      ))}
    </span>
  );
}

// `assets` ya viene ordenado created_at DESC desde el backend (catalog_routes.list_stores)
// — el primero de cada variante es el actual, el resto es historial.
function groupPosters(items: Asset[]) {
  const porVariante = new Map<string, Asset[]>();
  const otros: Asset[] = [];
  for (const a of items) {
    const m = a.label?.match(AUTO_LABEL_RE);
    if (m) {
      const grupo = porVariante.get(m[1]) ?? [];
      grupo.push(a);
      porVariante.set(m[1], grupo);
    } else {
      otros.push(a);
    }
  }
  const grupos = [...porVariante.entries()].map(([nombre, assets]) => ({
    nombre,
    actual: assets[0],
    historial: assets.slice(1),
  }));
  return { grupos, otros };
}

function PosterGroups({ items }: { items: Asset[] }) {
  const { grupos, otros } = groupPosters(items);
  if (grupos.length === 0 && otros.length === 0) {
    return <span className="text-muted-foreground">aún no disponible</span>;
  }
  return (
    <div className="mt-1 flex flex-col gap-2.5">
      {grupos.map((g) => (
        <div key={g.nombre} className="text-sm">
          <span className="text-xs font-medium text-muted-foreground">{g.nombre}: </span>
          <a href={g.actual.url} target="_blank" rel="noreferrer" className="text-primary hover:underline">
            cartel actual ({fecha(g.actual.created_at)})
          </a>
          {g.historial.length > 0 && (
            <details className="mt-0.5 pl-3 text-xs text-muted-foreground">
              <summary className="cursor-pointer hover:text-foreground">
                {g.historial.length} versión{g.historial.length > 1 ? "es" : ""} anterior
                {g.historial.length > 1 ? "es" : ""}
              </summary>
              <ul className="mt-1 flex flex-col gap-0.5">
                {g.historial.map((a) => (
                  <li key={a.id}>
                    <a href={a.url} target="_blank" rel="noreferrer" className="text-primary hover:underline">
                      {fecha(a.created_at)}
                    </a>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      ))}
      {otros.length > 0 && (
        <div className="text-sm">
          <span className="text-xs font-medium text-muted-foreground">Otros carteles: </span>
          <AssetList items={otros} />
        </div>
      )}
    </div>
  );
}

export default async function ImpresosPage() {
  let stores: Store[] = [];
  let error = "";
  try {
    stores = await apiGet<Store[]>("/api/stores");
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <div className="mb-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Printer className="h-5 w-5" />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">QR y cartel</h1>
      </div>
      <p className="mb-6 text-sm text-muted-foreground">
        Material listo para imprimir, por sucursal. El cartel se regenera solo cuando cambia el logo o
        el color de la marca; las versiones anteriores se quedan como historial.
      </p>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      <div className="flex flex-col gap-4">
        {stores.map((s) => (
          <Card key={s.id}>
            <CardContent className="p-4">
              <b className="text-foreground">{s.name}</b>
              <div className="mt-2 text-sm">
                QR: <AssetList items={s.assets.filter((a) => a.kind === "qr")} />
              </div>
              <div className="mt-2">
                <span className="text-sm text-foreground">Cartel:</span>
                <PosterGroups items={s.assets.filter((a) => a.kind === "poster")} />
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
      {stores.length === 0 && !error && (
        <p className="text-sm text-muted-foreground">Sin sucursales todavía.</p>
      )}
    </div>
  );
}
