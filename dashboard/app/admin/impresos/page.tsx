import { Printer } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent } from "@/components/ui/card";

// Vista de solo lectura: el QR y el/los cartel(es) los sube el superadmin (ver
// /superadmin/qr) una vez que Claude Design los compone — puede haber varios por
// tienda (tamaños, idiomas, entrada/pasillo). Aquí el admin solo descarga; reusa
// GET /api/stores (ya trae `assets`, mismo endpoint de /admin/catalogo y
// /admin/marca) en vez de un endpoint propio.
type Asset = { id: string; kind: "qr" | "poster"; label: string | null; url: string };
type Store = { id: string; name: string; kind: "tienda" | "online"; assets: Asset[] };

export const dynamic = "force-dynamic";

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

export default async function ImpresosPage() {
  let stores: Store[] = [];
  let error = "";
  try {
    // El en línea (M14) no lleva QR: su link es la raíz del subdominio.
    stores = (await apiGet<Store[]>("/api/stores")).filter((s) => s.kind !== "online");
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <div className="mb-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Printer className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">QR y cartel</h1>
      </div>
      <p className="mb-6 text-sm text-muted-foreground">
        Material listo para imprimir, por sucursal. Lo sube altavision — aquí solo se descarga.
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
              <ul className="mt-2 flex flex-col gap-1 text-sm">
                <li>
                  QR: <AssetList items={s.assets.filter((a) => a.kind === "qr")} />
                </li>
                <li>
                  Cartel: <AssetList items={s.assets.filter((a) => a.kind === "poster")} />
                </li>
              </ul>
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
